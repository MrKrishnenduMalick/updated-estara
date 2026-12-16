"""Lead qualification: a configurable 100-point model built only from evidence (never the AI).

Each factor shows its points and the evidence behind them, so a salesperson can see why a lead
is HOT, WARM or COLD. Weights and thresholds are initial hypotheses: an administrator can change
them (setting "lead_scoring"), and they should be calibrated against real outcomes. Every score
is stored with its evidence and model version (lead_scores), so the funnel can be audited and
classifications are never adjusted to flatter a conversion figure."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from app.models import BuyerPreferences

MODEL_VERSION = "lead-score-v2"
DEFAULT_WEIGHTS = {
    "purchase_intent": 20,
    "budget_clarity": 15,
    "requirements_clarity": 15,
    "purchase_timeline": 15,
    "property_suitability": 15,
    "engagement": 10,
    "next_step_willingness": 10,
}
DEFAULT_THRESHOLDS = {"hot": 75, "warm": 45}
LABELS = {
    "purchase_intent": "Purchase intent",
    "budget_clarity": "Budget clarity",
    "requirements_clarity": "Requirements clarity",
    "purchase_timeline": "Purchase timeline",
    "property_suitability": "Property suitability",
    "engagement": "Engagement",
    "next_step_willingness": "Next-step willingness",
}
# Kept for callers that read the old constants.
HOT, WARM = DEFAULT_THRESHOLDS["hot"], DEFAULT_THRESHOLDS["warm"]


@dataclass
class Evidence:
    """What the database shows about the lead (gathered by crm.service.rescore)."""

    visit_requested: bool = False
    visit_booked: bool = False
    callback_requested: bool = False
    buying_signals: int = 0
    objections: int = 0
    interactions: int = 0  # calls, tool turns and events
    suitable_matches: int = 0  # recommended homes that meet every must-have
    signals: list[str] = field(default_factory=list)


@dataclass
class Model:
    weights: dict[str, int] = field(default_factory=lambda: dict(DEFAULT_WEIGHTS))
    thresholds: dict[str, int] = field(default_factory=lambda: dict(DEFAULT_THRESHOLDS))

    @classmethod
    def from_setting(cls, value: dict[str, Any] | None) -> Model:
        m = cls()
        if value:
            for k, v in (value.get("weights") or {}).items():
                if k in m.weights and isinstance(v, int | float) and v >= 0:
                    m.weights[k] = int(v)
            for k, v in (value.get("thresholds") or {}).items():
                if k in m.thresholds and isinstance(v, int | float):
                    m.thresholds[k] = int(v)
        return m

    def category(self, score: int) -> str:
        if score >= self.thresholds["hot"]:
            return "hot"
        return "warm" if score >= self.thresholds["warm"] else "cold"


def _scaled(fraction: float, maximum: int) -> int:
    return round(max(0.0, min(1.0, fraction)) * maximum)


def qualify(
    p: BuyerPreferences | None,
    ev: Evidence | None = None,
    model: Model | None = None,
    *,
    visit_requested: bool = False,
    buying_signals: int = 0,
    objections: int = 0,
) -> tuple[int, str, list[dict[str, Any]]]:
    """(score 0-100, hot|warm|cold, factors with points, maximum and evidence)."""
    ev = ev or Evidence(
        visit_requested=visit_requested, buying_signals=buying_signals, objections=objections
    )
    m = model or Model()
    w = m.weights
    p = p or BuyerPreferences()
    factors: list[dict[str, Any]] = []

    def add(key: str, fraction: float, reason: str) -> None:
        factors.append(
            {
                "factor": LABELS[key],
                "key": key,
                "points": _scaled(fraction, w[key]),
                "max": w[key],
                "reason": reason,
            }
        )

    # Purchase intent: a stated purpose plus buying signals (asked about price, payment,
    # possession, availability, visiting).
    intent = (0.4 if p.purpose else 0.0) + min(0.6, 0.2 * ev.buying_signals)
    add(
        "purchase_intent",
        intent,
        ", ".join(
            x
            for x in [
                f"purpose: {p.purpose}" if p.purpose else "purpose not stated",
                f"{ev.buying_signals} buying signal(s)",
            ]
            if x
        ),
    )

    # Budget clarity: an amount, whether it is firm, and how it will be paid.
    b = 0.0
    why = []
    if p.budget_amount:
        b += 0.5
        why.append("budget amount stated")
        if p.budget_type in ("fixed", "maximum", "preferred") or (
            p.budget_type == "flexible" and p.stretch_pct
        ):
            b += 0.2
            why.append(f"{p.budget_type}" + (f" +{p.stretch_pct}%" if p.stretch_pct else ""))
    elif p.budget_segment:
        b += 0.2
        why.append(f"only a segment ({p.budget_segment})")
    if p.financing in ("own_funds", "loan_approved") or p.down_payment_pct or p.down_payment_amount:
        b += 0.3
        why.append(
            "financing ready"
            if p.financing in ("own_funds", "loan_approved")
            else "down payment stated"
        )
    elif p.financing:
        b += 0.15
        why.append(f"financing: {p.financing}")
    add("budget_clarity", b, ", ".join(why) or "no budget yet")

    known = [
        n
        for n, ok in (
            ("location", bool(p.cities or p.localities)),
            ("type", bool(p.property_types)),
            ("size", p.bedrooms_min is not None or bool(p.area_min)),
        )
        if ok
    ]
    add(
        "requirements_clarity",
        len(known) / 3,
        f"{len(known)} of 3 known" + (f" ({', '.join(known)})" if known else ""),
    )

    t = p.timeline_months
    tf, tw = (
        (0.0, "no timeline yet")
        if t is None
        else (1.0, f"within {t} month(s)")
        if t <= 3
        else (0.75, f"within {t} months")
        if t <= 6
        else (0.45, "within a year")
        if t <= 12
        else (0.2, "more than a year away")
    )
    add("purchase_timeline", tf, tw)

    s = ev.suitable_matches
    add(
        "property_suitability",
        1.0 if s >= 2 else (0.6 if s == 1 else 0.0),
        f"{s} recommended home(s) meet every must-have" if s else "no suitable home found yet",
    )

    n = ev.interactions
    add(
        "engagement",
        1.0 if n >= 8 else (0.6 if n >= 4 else (0.3 if n >= 1 else 0.0)),
        f"{n} interaction(s)" + (f", {ev.objections} objection(s) raised" if ev.objections else ""),
    )

    nxt, why_n = (
        (1.0, "site visit booked")
        if ev.visit_booked
        else (0.8, "site visit requested")
        if ev.visit_requested
        else (0.5, "open to a visit")
        if p.site_visit_interest
        else (0.4, "asked for a callback")
        if ev.callback_requested
        else (0.0, "no next step agreed")
    )
    add("next_step_willingness", nxt, why_n)

    total = sum(w.values()) or 100
    score = round(100 * sum(f["points"] for f in factors) / total)
    return score, m.category(score), factors
