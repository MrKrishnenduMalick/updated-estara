"""The structured buyer context (specification section 4.1): everything known about the buyer,
in one object, rebuilt from the database on every turn. Tara reads it so the buyer never has to
repeat themselves; the CRM shows the same object.

Confirmed statements and assumptions are kept apart: a requirement inferred from a cue
("my parents will live with me" -> near a hospital) is listed under `assumptions` until the
buyer confirms it."""

from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app import vocab
from app.crm import service as crm
from app.memory import service as memory
from app.models import Lead, LeadEvent, LeadProperty, Property, SiteVisit
from app.money import short_price

PURPOSE_LABELS = {
    "self_use": "to live in",
    "family_home": "a family home",
    "investment": "investment",
    "rental_income": "rental income",
    "second_home": "a second home",
    "office_use": "business use",
}


def _money(v: Any, cur: str | None) -> str | None:
    return short_price(v, cur or "INR") if v is not None else None


def compact(v: Any) -> Any:
    """Drop empty values (None, "", [], {}) recursively; booleans and zeros stay."""
    if isinstance(v, dict):
        out = {k: compact(x) for k, x in v.items()}
        return {k: x for k, x in out.items() if x not in (None, "", [], {})}
    if isinstance(v, list):
        return [compact(x) for x in v if x not in (None, "", [], {})]
    return v


async def build(
    db: AsyncSession, lead: Lead, state: dict[str, Any] | None = None, *, full: bool = False
) -> dict[str, Any]:
    """The context object; compact (empty fields dropped) unless full=True (CRM page)."""
    out = await _build(db, lead, state or {})
    return out if full else compact(out)


async def _build(db: AsyncSession, lead: Lead, state: dict[str, Any]) -> dict[str, Any]:
    p = crm.prefs(lead)
    rows = await memory.active(db, lead.id)
    confirmed = [r for r in rows if r.source == "explicit"]
    assumed = [r for r in rows if r.source == "inferred"]
    cur = p.budget_currency
    cap = None
    if p.budget_amount is not None:
        b = crm.buyer_of(lead)
        cap = b.cap()
    by_key: dict[str, list[Any]] = {}
    for r in confirmed:
        by_key.setdefault(r.key, []).append(r)

    async def codes(relation: str) -> list[dict[str, Any]]:
        q = await db.execute(
            select(Property.property_code, Property.name)
            .join(LeadProperty, LeadProperty.property_id == Property.id)
            .where(LeadProperty.lead_id == lead.id, LeadProperty.relation == relation)
            .limit(10)
        )
        return [{"property_id": c, "name": n} for c, n in q.all()]

    visit = await db.scalar(
        select(SiteVisit)
        .where(SiteVisit.lead_id == lead.id)
        .order_by(SiteVisit.created_at.desc())
        .limit(1)
    )
    objections = list(
        await db.scalars(
            select(LeadEvent.detail)
            .where(LeadEvent.lead_id == lead.id, LeadEvent.kind == "objection")
            .order_by(LeadEvent.created_at.desc())
            .limit(5)
        )
    )
    hist = await memory.history(db, lead.id, limit=60)
    by_id = {r.id: r for r in hist}
    corrections = [
        {
            "what": r.key,
            "was": r.value,
            "now": by_id[r.superseded_by].value,
            "changed_at": r.superseded_at.isoformat() if r.superseded_at else None,
        }
        for r in hist
        if r.status == "superseded"
        and r.superseded_by in by_id
        and by_id[r.superseded_by].value != r.value
    ]
    shortlist = state.get("shortlist") or []
    return {
        "identity": {
            "name": lead.full_name,
            "verified": bool(lead.identity_verified_at),
            "method": lead.identity_method,
            "returning": bool(state.get("previous")),
        },
        "purpose": {"value": p.purpose, "label": PURPOSE_LABELS.get(p.purpose or "", p.purpose)},
        "location": {
            "countries": p.countries,
            "cities": p.cities,
            "localities": p.localities,
            "mandatory": any(r.key == "location" and r.priority == "mandatory" for r in confirmed),
        },
        "important_places": [
            {"what": r.note or "workplace", "place": r.value, "priority": r.priority}
            for r in by_key.get("workplace", [])
        ],
        "budget": {
            "minimum": _money(p.budget_min, cur),
            "preferred": _money(p.budget_amount, cur)
            if p.budget_type in (None, "preferred", "flexible")
            else None,
            "maximum": _money(cap, cur)
            if cap is not None and p.budget_type in ("maximum", "fixed", "flexible", "preferred")
            else None,
            "stated": _money(p.budget_amount, cur),
            "currency": cur,
            "type": p.budget_type,
            "flexibility": (
                "can stretch "
                + (f"{p.stretch_pct}%" if p.stretch_pct else "a little (amount not confirmed)")
            )
            if p.budget_type == "flexible"
            else ("strict" if p.budget_type in ("maximum", "fixed") else None),
            "financing": p.financing,
            "down_payment": (
                f"{p.down_payment_pct}%"
                if p.down_payment_pct
                else _money(p.down_payment_amount, cur)
            ),
            "includes_registration_and_taxes": p.budget_includes_charges,
            "segment": p.budget_segment,
        },
        "property_type": p.property_types,
        "bedrooms": {
            "min": p.bedrooms_min,
            "max": p.bedrooms_max,
            "mandatory": any(r.key == "bedrooms" and r.priority == "mandatory" for r in confirmed),
        },
        "area_min": float(p.area_min) if p.area_min is not None else None,
        "family": {
            "size": p.family_size,
            "needs": [r.label for r in confirmed if r.key in ("family",)],
        },
        "amenities": p.amenities,
        "requirements": [
            {"key": r.key, "label": r.label, "value": r.value, "priority": r.priority}
            for r in confirmed
            if r.key in vocab.PROXIMITY_KEYS
            or r.key in vocab.FEATURE_KEYS
            or r.key in ("possession_by", "ready_to_move", "amenity")
        ],
        "must_haves": [r.label for r in confirmed if r.priority == "mandatory"],
        "flexible": [r.label for r in confirmed if r.priority in ("flexible", "exploratory")],
        "assumptions": [
            {"key": r.key, "label": r.label, "why": r.note, "status": "not confirmed by the buyer"}
            for r in assumed
        ],
        "timeline": {"months": p.timeline_months, "text": p.timeline_text},
        "decision_makers": p.decision_makers,
        "shortlist": [
            {"position": i + 1, "property_id": x.get("code"), "name": x.get("name")}
            for i, x in enumerate(shortlist[:6])
        ],
        "active_property": state.get("active"),
        "preferred_properties": await codes("favourite"),
        "rejected_properties": await codes("rejected"),
        "previous_objections": objections,
        "corrections": corrections[:5],
        "site_visit": (
            {
                "status": visit.status,
                "property_id": str(visit.property_id or ""),
                "when": visit.scheduled_at.isoformat() if visit.scheduled_at else None,
            }
            if visit
            else None
        ),
        "lead_score": {"score": lead.score, "category": lead.temperature},
        "last_interaction": lead.last_contact_at.isoformat() if lead.last_contact_at else None,
        "next_action": lead.next_action,
        "language": lead.language,
    }
