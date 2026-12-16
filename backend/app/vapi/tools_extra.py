"""Buyer identity and requirements, verified knowledge, and site-visit interest.

Declared with the same @tool decorator as app/vapi/tools.py, so they are part of the single
registry (app/integrations/tool_registry.py) and synced to Vapi like every other tool."""

from __future__ import annotations

import re
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import func, select

from app import vocab
from app.crm import service as crm
from app.memory import service as memory
from app.models import LeadEvent
from app.notify import notify
from app.vapi.tools import (
    PID,
    START_MESSAGES,
    B,
    S,
    ToolContext,
    _property,
    tool,
)
from app.visits import service as visits

START_MESSAGES.update(
    {
        "identify_buyer": "",
        "save_buyer_requirement": "",
        "record_site_visit_interest": "",
        "search_verified_knowledge": "Let me check that for you.",
        "analyze_buyer_turn": "",
    }
)


@tool(
    "identify_buyer",
    "Recognise a returning buyer on a web call or from a different number. Pass the phone "
    "number they give and their name. Earlier details are shared only if both match an "
    "existing record (identity 'verified'); otherwise treat them as a new buyer and reveal "
    "nothing.",
    {"phone": S, "name": S},
    ["phone", "name"],
)
async def identify_buyer(ctx: ToolContext, a: dict[str, Any]) -> dict[str, Any]:
    lead = await ctx.lead()
    phone = memory.clean_phone(a.get("phone"))
    name = str(a.get("name") or "").strip()[:120]
    if phone is None:
        return {"status": "needs", "message": "That number seems incomplete; ask for it again."}
    lead, outcome = await memory.assign_phone(ctx.db, lead, phone, name, call=ctx.call)
    if outcome == "saved":
        if name and not lead.full_name:
            lead.full_name = name
        return {
            "status": "ok",
            "identity": "new",
            "message": "No earlier enquiry with this number. Continue as a new buyer.",
        }
    if outcome != "recognised":
        await crm.event(
            ctx.db,
            lead,
            "note",
            "Gave a number that is on another record; the name did not match, so nothing "
            "was shared.",
            actor="system",
        )
        return {
            "status": "ok",
            "identity": "not_verified",
            "instruction": "Treat them as a new buyer. Don't mention any earlier enquiry or "
            "details. Ask for their needs as usual.",
        }
    existing = lead
    crm.touch(existing)
    await crm.event(
        ctx.db,
        existing,
        "identity",
        "Recognised on a new call by phone and name",
        actor="system",
        call_id=ctx.call.id,
    )
    reqs = await memory.active(ctx.db, existing.id)
    return {
        "status": "ok",
        "identity": "verified",
        "welcome_back": existing.full_name,
        "profile": crm.profile_text(existing),
        "requirements": memory.spoken(reqs),
        "instruction": "Welcome them back by name and confirm the key needs in one sentence "
        "(they may have changed). Don't ask again for what you know.",
    }


@tool(
    "save_buyer_requirement",
    "Save one requirement with how much it matters. priority: mandatory (a must-have or "
    "deal-breaker; matching never compromises it), strong, flexible or exploratory. source: "
    "explicit if the buyer said it, inferred if you concluded it (confirm it later). Keys: "
    "near_hospital, near_school, near_metro, near_business_district, near_airport, "
    "near_supermarket, near_park (value: distance such as 'within 3 km'), possession_by "
    "(e.g. 'December 2027'), ready_to_move, bedrooms, location, property_type, budget, "
    "amenity, workplace, transport, family, purpose, other. Set withdraw true when the buyer "
    "drops a requirement.",
    {
        "key": S | {"enum": sorted(vocab.REQUIREMENT_KEYS)},
        "value": S,
        "priority": S | {"enum": list(vocab.REQUIREMENT_PRIORITIES)},
        "source": S | {"enum": list(vocab.REQUIREMENT_SOURCES)},
        "note": S,
        "withdraw": B,
    },
    ["key"],
)
async def save_buyer_requirement(ctx: ToolContext, a: dict[str, Any]) -> dict[str, Any]:
    lead = await ctx.lead()
    key = a["key"]
    if a.get("withdraw"):
        n = await memory.withdraw(ctx.db, lead, key, a.get("value"))
        await crm.event(
            ctx.db,
            lead,
            "requirement_change",
            f"Dropped: {key}",
            actor=ctx.actor,
            call_id=ctx.call.id,
        )
        return {"status": "ok", "withdrawn": n}
    value: Any = a.get("value")
    if key == "ready_to_move":
        value = value or "yes"
    if value in (None, ""):
        return {"status": "needs", "message": f"What exactly is needed for {key}?"}
    p = crm.prefs(lead)
    # Keep the profile snapshot (used by search) in step with core requirements.
    if key == "bedrooms" and (n := memory.parse_int(value)) is not None:
        p.bedrooms_min = p.bedrooms_max = n
    elif key == "property_type" and value in vocab.PROPERTY_TYPES:
        p.property_types = sorted({*p.property_types, value})
    elif key == "location":
        place = str(value).strip().title()
        if place.lower() not in [c.lower() for c in p.cities + p.localities]:
            p.localities = sorted({*p.localities, place})
    elif key == "budget":
        from app.parsing import parse_amount

        amount, cur = parse_amount(value, p.budget_currency)
        if amount:
            p.budget_amount, p.budget_currency = amount, cur or p.budget_currency or "INR"
            if a.get("priority") == "mandatory":
                p.budget_type = "maximum"
    elif key == "possession_by" and memory.date_of(value) is None:
        return {"status": "needs", "message": "Ask by when they need possession (month and year)."}
    row, old, what = await memory.save(
        ctx.db,
        lead,
        key,
        value,
        priority=a.get("priority"),
        source=a.get("source") or "explicit",
        note=a.get("note"),
        call_id=ctx.call.id,
        actor=ctx.actor,
    )
    if what == "changed" and old is not None:
        await crm.event(
            ctx.db,
            lead,
            "requirement_change",
            f"{old.label} → {row.label}",
            actor=ctx.actor,
            call_id=ctx.call.id,
        )
    await crm.rescore(ctx.db, lead)
    out: dict[str, Any] = {
        "status": "ok",
        "saved": row.label,
        "priority": row.priority,
        "result": what,
    }
    if what == "changed" and old is not None:
        out["replaced"] = old.label
    if row.source == "inferred":
        out["instruction"] = "This is inferred: confirm it with the buyer before relying on it."
    return out


@tool(
    "search_verified_knowledge",
    "Answer a company, project, process, legal, payment-process, document or policy question "
    "from verified company documents only. Returns cited passages, or not_found. Prices, "
    "availability, offers and possession come from the property tools instead.",
    {
        "question": S
        | {"description": "The buyer's question, with pronouns replaced by what they refer to"},
        "property_id": PID,
    },
    ["question"],
)
async def search_verified_knowledge(ctx: ToolContext, a: dict[str, Any]) -> dict[str, Any]:
    lead = await ctx.lead()
    question = str(a["question"])[:500]
    prop = await _property(ctx.db, a.get("property_id"), ctx.call.lead_id)
    state = ctx.call.state or {}
    if (
        prop is None
        and state.get("active")
        and re.search(
            r"\b(it|this|that|the first|the second|the third|this one|that one)\b", question, re.I
        )
    ):
        prop = await _property(ctx.db, state["active"], ctx.call.lead_id)
    from app.rag import retrieval

    found = await retrieval.answer(
        ctx.db,
        question,
        prop=prop,
        call_id=ctx.call.vapi_call_id,
        context={"last_question": state.get("last_kb_question")},
    )
    ctx.call.state = {**state, "last_kb_question": question}
    if found["status"] == "partial":
        found["instruction"] = (
            "Answer only the parts with passages; for the others, say the "
            "team will confirm. Never fill a gap yourself."
        )
        return found
    if found["status"] == "conflict":
        found["instruction"] = (
            "Verified documents disagree on this. Don't state either figure "
            "as fact; say the team will confirm the correct position."
        )
        found["say"] = (
            "Our documents don't agree on that, so I'd rather have the team confirm "
            "it than give you the wrong figure."
        )
    if found["status"] == "verified":
        return found | {
            "instruction": "Answer only from these passages, in your own words. Don't add "
            "anything they don't say. If a passage has freshness_warnings, say the team will "
            "confirm the latest position."
            + (
                " For price, availability or possession use authoritative_property_facts or "
                "the property tools, not the passages."
                if found.get("dynamic_topics")
                else ""
            ),
        }
    # Fail closed: say so, and make sure a person follows up (once per question per call).
    already = await ctx.db.scalar(
        select(func.count())
        .select_from(LeadEvent)
        .where(
            LeadEvent.lead_id == lead.id,
            LeadEvent.kind == "unanswered",
            LeadEvent.call_id == ctx.call.id,
            LeadEvent.detail == question,
        )
    )
    if not already:
        await crm.event(ctx.db, lead, "unanswered", question, actor=ctx.actor, call_id=ctx.call.id)
        await crm.assign(ctx.db, lead)
        await crm.add_follow_up(
            ctx.db,
            lead,
            "send_details",
            note=f"Unanswered question: {question}",
            due_at=datetime.now(UTC) + timedelta(days=1),
            created_by=ctx.actor,
        )
        await notify(
            ctx.db, "unanswered_question", "A buyer's question needs an answer", question, lead=lead
        )
    if found["status"] == "conflict":
        return {k: v for k, v in found.items() if k != "passages"} | {"follow_up": "created"}
    out: dict[str, Any] = {
        "status": "not_found",
        "say": "I don't have a confirmed answer on that yet. I'll have the team check and get "
        "back to you rather than give you something incorrect.",
        "follow_up": "created",
        **({"reason": found["reason"]} if found.get("reason") else {}),
    }
    if found.get("authoritative_property_facts") and found.get("dynamic_topics"):
        out["authoritative_property_facts"] = found["authoritative_property_facts"]
        out["dynamic_topics"] = found["dynamic_topics"]
        out["instruction"] = (
            "Documents are not used for live values. For price, availability or possession "
            "use authoritative_property_facts or the property tools."
        )
        out.pop("say", None)
    return out


@tool(
    "record_site_visit_interest",
    "Record where a site visit stands before a time is booked: offered (you suggested it), "
    "accepted (the buyer wants to visit) or declined. Booking a time is book_site_visit.",
    {"response": S | {"enum": ["offered", "accepted", "declined"]}, "property_id": PID},
    ["response"],
)
async def record_site_visit_interest(ctx: ToolContext, a: dict[str, Any]) -> dict[str, Any]:
    lead = await ctx.lead()
    prop = await _property(ctx.db, a.get("property_id"), ctx.call.lead_id)
    await visits.offer(
        ctx.db, lead, prop, a["response"], actor=ctx.actor, data_source=ctx.call.data_source
    )
    await crm.rescore(ctx.db, lead)
    nxt = {
        "offered": "Wait for their answer.",
        "accepted": "Get times with get_visit_slots, then book with book_site_visit. It is not "
        "booked yet.",
        "declined": "Respect it. Ask what would help instead (details, a callback).",
    }[a["response"]]
    return {"status": "ok", "visit": a["response"], "next": nxt}


@tool(
    "analyze_buyer_turn",
    "Business analysis of the buyer's latest message. Pass it word for word on turns about "
    "their search, a property, an objection, a comparison or a visit. The backend understands "
    "it (English, Hindi, Hinglish, Bengali), saves what the buyer stated to their profile, "
    "resolves references such as 'the second one', runs the matching and business rules, and "
    "returns: what was understood, the buyer's full context, checked facts, matches with "
    "reasons and trade-offs, missing information, and constraints you must respect. It does "
    "not tell you what to say or ask: you decide that.",
    {
        "message": S | {"description": "The buyer's latest message, verbatim"},
        "property_id": PID,
    },
    ["message"],
)
async def analyze_buyer_turn(ctx: ToolContext, a: dict[str, Any]) -> dict[str, Any]:
    from app.engine.consultant import consult

    return await consult(ctx, a)
