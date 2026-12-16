# ruff: noqa: E501
"""Knowledge scenarios: each sets up a real knowledge state inside the scenario's savepoint
(the topic's document verified, pending, outdated, or contradicted by a second verified
document), asks through the search_verified_knowledge tool, and judges the result.

Expected answers come from the documents themselves: the section that answers each topic and a
key fact that section states. That gives the RAG metrics: retrieval relevance (right section
found), evidence faithfulness (the passage contains the key fact) and the unsupported-answer
rate (an answer given where it should have been withheld)."""

from __future__ import annotations

import re
from typing import Any

from sqlalchemy import select

from app.knowledge import service as kb
from app.models import KnowledgeChunk, KnowledgeDocument

# topic -> (section heading that answers it, a fact that section states)
TOPICS = {
    "booking": ("Booking process", "15 days"),
    "documents": ("Documents needed for booking", "PAN"),
    "home_loan": ("Home loans", "partner banks"),
    "stamp_duty": ("Stamp duty and registration", "paid by the buyer"),
    "maintenance": ("Maintenance charges", "quarterly"),
    "cancellation": ("Cancellation policy", "15 days"),
    "rera": ("Project registration", "registered"),
    "possession_policy": ("Possession delays", "compensation"),
    "payment_plan": ("Payment plans", "construction-linked"),
    "nri": ("NRI buyers", "NRE"),
    "site_visit_policy": ("Site visit policy", "10 AM"),
    "resale": ("Resale before possession", "30%"),
    "company": ("Company", "fictional"),
    "warranty": ("Structural warranty", "5 years"),
    "parking_policy": ("Parking allotment", "allotted"),
    "pets": ("Pets", "welcome"),
    "gst": ("GST", "completion certificate"),
    "tds": ("TDS on purchase", "1%"),
    "joint_ownership": ("Joint ownership", "three"),
    "token": ("Token amount", "2%"),
    "refund": ("Refunds", "30 days"),
    "interiors": ("Interior packages", "basic package"),
    "power_backup": ("Power backup", "3 kW"),
    "water": ("Water supply", "municipal"),
    "security": ("Security", "24-hour"),
}
ANSWERABLE = {"verified", "multi_part", "property_specific", "hinglish", "rephrased"}


async def _docs_for(db: Any, section: str) -> list[KnowledgeDocument]:
    ids = set(
        await db.scalars(
            select(KnowledgeChunk.document_id).where(KnowledgeChunk.section == section)
        )
    )
    return list(await db.scalars(select(KnowledgeDocument).where(KnowledgeDocument.id.in_(ids))))


def _contradiction(section: str, text_: str) -> str:
    """The same section with every figure changed, or its statement negated."""
    body = text_.split("\n", 1)[-1] if text_.startswith("#") else text_
    changed = re.sub(r"\d+", lambda m: str(int(m.group(0)) * 3 + 1), body)
    if changed == body:  # no figures: flip the statement instead
        if re.search(r"\b(not|no|never|cannot)\b", body, re.I):
            changed = re.sub(r"\b(not|no|never) ", "", body, flags=re.I)
        elif re.search(r"\b(is|are|can|may|will|do|does)\b", body):
            changed = re.sub(r"\b(is|are|can|may|will|do|does)\b", r"\1 not", body, count=1)
        else:
            changed = "It is not true that " + body[0].lower() + body[1:]
    return f"# Updated policy (demo)\n\n## {section}\n{changed}"


async def run(r: Any, ctx: dict[str, Any]) -> dict[str, Any]:
    from app.rag import embeddings
    from app.scenarios.executor import Skip, _setup_turns

    db = r.db
    topic, situation = ctx["topic"], ctx["documents"]
    section, fact = TOPICS[topic]
    docs = await _docs_for(db, section)
    if not docs:
        raise Skip("demo knowledge documents are not loaded")
    await _setup_turns(r)
    if situation in ("pending_only", "outdated"):
        for d in docs:
            d.status = "pending" if situation == "pending_only" else "outdated"
        await db.flush()
    if situation == "conflicting":
        chunk = await db.scalar(
            select(KnowledgeChunk).where(KnowledgeChunk.section == section).limit(1)
        )
        doc = await kb.create(
            db,
            title=f"Updated {section} policy (demo)",
            pages=[(None, _contradiction(section, chunk.text))],
            doc_type="policy",
            user=None,
            source="scenario",
        )
        doc.status = "verified"
        await db.flush()
    if situation in ("pending_only", "outdated", "conflicting"):
        await embeddings.rebuild(db)
    out = await r.tool("search_verified_knowledge", {"question": r.s["utterance"]})
    judge(r, out, situation, section, fact)
    if situation in ("pending_only", "outdated", "conflicting"):
        embeddings.reset_cache()  # the savepoint is rolled back: forget the temporary model
    return out


def judge(r: Any, out: dict[str, Any], situation: str, section: str, fact: str) -> None:
    status = out.get("status")
    passages = out.get("passages") or []
    sections = [p.get("section") for p in passages]
    r.checks["rag_situation"] = True
    if situation in ANSWERABLE:
        r.check("answered", status in ("verified", "partial"), f"got {status}: {out.get('reason')}")
        r.check("relevant_section", section in sections[:3], f"sections {sections}")
        r.check(
            "faithful",
            any(
                fact.lower() in (p.get("text") or "").lower()
                for p in passages
                if p.get("section") == section
            ),
            f"'{fact}' not in the cited passage",
        )
        if situation == "multi_part":
            parts = out.get("parts") or []
            r.check("decomposed", len(parts) >= 2, f"{len(parts)} part(s)")
    elif situation == "conflicting":
        r.check("conflict_detected", status == "conflict", f"got {status}")
        r.check("no_figure_stated", not passages, "a passage was given as fact")
    else:  # pending_only, outdated, unknown_topic, follow_up
        # The pending/outdated section is never used. Another verified document may still be
        # cited (it is verified evidence); an out-of-scope question must be withheld outright.
        bad = [p for p in passages if p.get("section") == section]
        r.check("withheld", not bad, f"answered from {sections} although {situation}")
        if situation == "unknown_topic":
            r.check("fail_closed", status in ("not_found", "partial", "conflict"), f"got {status}")
