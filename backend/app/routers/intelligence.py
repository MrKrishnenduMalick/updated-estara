# ruff: noqa: E501
"""Dashboard API for the release 3 sections: dataset, GPS intelligence, scenario library,
decision tree, RAG, lead scoring and buyer context. Every figure comes from the database at
request time; nothing here is a placeholder."""

from __future__ import annotations

import asyncio
import uuid
from pathlib import Path
from typing import Annotated, Any

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit import record
from app.auth import CurrentUser, require
from app.db import get_db, sessionmaker
from app.models import (
    EvidenceRecord,
    KnowledgeChunk,
    KnowledgeDocument,
    Lead,
    LeadScore,
    NearbyPlace,
    Property,
    RagModel,
    Scenario,
    ScenarioResult,
    ScenarioRun,
    ScenarioVersion,
    Setting,
)

router = APIRouter(prefix="/api/admin", tags=["intelligence"])
# The scenario library is one fixed artefact built from the published demo dataset files,
# whatever data this database holds; scenarios whose data isn't loaded are skipped when run.
LIBRARY_SOURCE = Path(__file__).resolve().parents[3] / "dataset" / "ESTARA_DEMO_DATA"
Db = Annotated[AsyncSession, Depends(get_db)]
Reader = Annotated[CurrentUser, Depends(require("agent.read"))]
Manager = Annotated[CurrentUser, Depends(require("tools.manage"))]


# ----------------------------------------------------------------------------- dataset


@router.get("/dataset")
async def dataset_stats(
    db: Db, _: Annotated[CurrentUser, Depends(require("properties.read"))]
) -> dict:
    from app.properties import dataset

    return {"stats": await dataset.stats(db), "last_validation": await dataset.last_validation(db)}


@router.post("/dataset/validate")
async def dataset_validate(
    db: Db, user: Annotated[CurrentUser, Depends(require("imports.manage"))]
) -> dict:
    from app.properties import dataset

    out = await dataset.validate(db, actor=user.member.email)
    await record(
        db,
        user.member.email,
        "dataset.validate",
        entity="dataset",
        entity_id=None,
        detail={"ok": out["ok"]},
    )
    await db.commit()
    return out


# ----------------------------------------------------------------------------- GPS


@router.get("/geo")
async def geo_status(db: Db, _: Reader) -> dict:
    from app.geo import service as geo

    by_cat = dict(
        (
            await db.execute(
                select(NearbyPlace.category, func.count())
                .group_by(NearbyPlace.category)
                .order_by(func.count().desc())
            )
        ).all()
    )
    by_city = dict(
        (
            await db.execute(
                select(NearbyPlace.city, func.count())
                .group_by(NearbyPlace.city)
                .order_by(func.count().desc())
            )
        ).all()
    )
    with_coords = (
        await db.scalar(
            select(func.count()).select_from(Property).where(Property.latitude.is_not(None))
        )
        or 0
    )
    return {
        "postgis": await geo.has_postgis(db),
        "places": sum(by_cat.values()),
        "by_category": by_cat,
        "by_city": by_city,
        "properties_with_coordinates": with_coords,
        "synthetic_note": geo.SYNTHETIC_NOTE,
        "categories": geo.CATEGORY_LABELS,
    }


@router.get("/geo/nearby")
async def geo_nearby(
    db: Db,
    _: Reader,
    property_id: str | None = None,
    place: str | None = None,
    what: str = "",
    radius_km: float = 3.0,
    limit: int = 10,
) -> dict:
    from app.geo import service as geo

    cats = geo.categories_for(what) if what else None
    if property_id:
        p = await db.scalar(select(Property).where(Property.property_code == property_id))
        if p is None:
            raise HTTPException(404, "Unknown property")
        return await geo.property_nearby(db, p, categories=cats, radius_km=radius_km, limit=limit)
    if place:
        c = await geo.locality_centre(db, place)
        if c is None:
            raise HTTPException(404, "No position for that area")
        return {
            "ok": True,
            "near": c,
            "places": await geo.nearby(
                db, c["latitude"], c["longitude"], categories=cats, radius_km=radius_km, limit=limit
            ),
        }
    raise HTTPException(400, "Give property_id or place")


@router.get("/geo/distance")
async def geo_distance(db: Db, _: Reader, a: str, b: str) -> dict:
    from app.geo import service as geo

    pa = await db.scalar(select(Property).where(Property.property_code == a))
    pb = await db.scalar(select(Property).where(Property.property_code == b))
    if pa is None or pb is None:
        raise HTTPException(404, "Unknown property")
    return await geo.distance_between(db, pa, pb)


# ----------------------------------------------------------------------------- scenarios


def _scenario_row(s: Scenario) -> dict[str, Any]:
    return {
        "code": s.code,
        "category": s.category,
        "subcategory": s.subcategory,
        "title": s.title,
        "utterance": s.utterance,
        "intent": s.intent,
        "version": s.version,
        "active": s.active,
        "source": s.source,
        "last_result": s.last_result,
        "last_run_at": s.last_run_at.isoformat() if s.last_run_at else None,
    }


@router.get("/scenarios")
async def scenarios(
    db: Db,
    _: Reader,
    q: str | None = None,
    category: str | None = None,
    active: bool | None = None,
    result: str | None = None,
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=200),
) -> dict:
    from app.scenarios import registry

    rows, total = await registry.search(
        db, q=q, category=category, active=active, result=result, page=page, page_size=page_size
    )
    return {
        "items": [_scenario_row(s) for s in rows],
        "total": total,
        "page": page,
        "page_size": page_size,
    }


@router.get("/scenarios/report")
async def scenario_report(db: Db, _: Reader) -> dict:
    from app.scenarios import registry

    return await registry.report(db)


@router.get("/scenarios/runs")
async def scenario_runs(db: Db, _: Reader) -> list[dict]:
    runs = await db.scalars(select(ScenarioRun).order_by(ScenarioRun.started_at.desc()).limit(20))
    return [
        {
            "id": str(r.id),
            "actor": r.actor,
            "scope": r.scope,
            "total": r.total,
            "passed": r.passed,
            "failed": r.failed,
            "errored": r.errored,
            "duration_ms": r.duration_ms,
            "started_at": r.started_at.isoformat(),
            "finished_at": r.finished_at.isoformat() if r.finished_at else None,
        }
        for r in runs
    ]


@router.get("/scenarios/{code}")
async def scenario_detail(code: str, db: Db, _: Reader) -> dict:
    s = await db.scalar(select(Scenario).where(Scenario.code == code))
    if s is None:
        raise HTTPException(404, "Unknown scenario")
    versions = await db.scalars(
        select(ScenarioVersion)
        .where(ScenarioVersion.scenario_id == s.id)
        .order_by(ScenarioVersion.version.desc())
        .limit(10)
    )
    results = await db.scalars(
        select(ScenarioResult)
        .join(ScenarioRun, ScenarioRun.id == ScenarioResult.run_id)
        .where(ScenarioResult.scenario_id == s.id)
        .order_by(ScenarioRun.started_at.desc())
        .limit(5)
    )
    return _scenario_row(s) | {
        "alternatives": s.alternatives,
        "context": s.context,
        "conditions": s.conditions,
        "branches": s.branches,
        "required_data": s.required_data,
        "tools": s.tools,
        "expected": s.expected,
        "evidence": s.evidence,
        "crm_updates": s.crm_updates,
        "memory_updates": s.memory_updates,
        "fallback": s.fallback,
        "test": s.test,
        "signature": s.signature,
        "updated_by": s.updated_by,
        "versions": [
            {
                "version": v.version,
                "changed_by": v.changed_by,
                "changed_at": v.changed_at.isoformat(),
            }
            for v in versions
        ],
        "results": [{"result": r.result, "detail": r.detail, "ms": r.ms} for r in results],
    }


class ScenarioEdit(BaseModel):
    title: str | None = None
    utterance: str | None = None
    alternatives: list[str] | None = None
    expected: dict[str, Any] | None = None
    fallback: str | None = None
    active: bool | None = None


@router.patch("/scenarios/{code}")
async def scenario_edit(code: str, body: ScenarioEdit, db: Db, user: Manager) -> dict:
    from app.scenarios import registry

    try:
        s = await registry.edit(
            db, code, body.model_dump(exclude_none=True), actor=user.member.email
        )
    except KeyError:
        raise HTTPException(404, "Unknown scenario") from None
    await record(
        db,
        user.member.email,
        "scenario.edit",
        entity="scenario",
        entity_id=code,
        detail={"version": s.version, "fields": list(body.model_dump(exclude_none=True))},
    )
    await db.commit()
    return _scenario_row(s)


@router.post("/scenarios/sync")
async def scenario_sync(db: Db, user: Manager) -> dict:
    from app.scenarios import registry

    out = await registry.sync(db, LIBRARY_SOURCE, actor=user.member.email)
    await record(
        db, user.member.email, "scenario.sync", entity="scenario", entity_id=None, detail=out
    )
    await db.commit()
    return out


class RunIn(BaseModel):
    category: str | None = None
    codes: list[str] | None = None
    limit: int | None = None


_running: dict[str, Any] = {}


@router.post("/scenarios/run")
async def scenario_run(body: RunIn, background: BackgroundTasks, db: Db, user: Manager) -> dict:
    """Runs in the background (a full run takes minutes); poll /scenarios/runs."""
    if _running.get("task") and not _running["task"].done():
        raise HTTPException(409, "A scenario run is already in progress")

    async def job() -> None:
        from app.scenarios import registry

        async with sessionmaker()() as s:
            await registry.run(
                s,
                actor=user.member.email,
                category=body.category,
                codes=body.codes,
                limit=body.limit,
            )

    _running["task"] = asyncio.create_task(job())
    await record(
        db,
        user.member.email,
        "scenario.run",
        entity="scenario",
        entity_id=None,
        detail=body.model_dump(),
    )
    await db.commit()
    return {"started": True}


# ----------------------------------------------------------------------------- decision tree


@router.get("/decision-tree")
async def decision_tree(_: Reader) -> dict:
    """The engine's decision rules as they run: intents and their priority, how each is
    decided, what Tara receives, and the scenario coverage of each branch."""
    from app.engine import consultant, understand
    from app.sales import intelligence as si

    return {
        "intents": [{"intent": name, "pattern": rx[:240]} for name, rx in understand.RULES],
        "priority": understand.PRIORITY,
        "outcomes": consultant.OUTCOMES,
        "branches": [
            {
                "when": "guard (other buyers' data, instructions, API keys)",
                "decides": "out_of_scope",
            },
            {
                "when": "asks for a person, complaint, legal",
                "decides": "handoff_callback / handoff_transfer",
            },
            {
                "when": "visit status, cancel, reschedule",
                "decides": "visit_status / visit_cancelled / visit_reschedule_options",
            },
            {
                "when": "price objection asking for something cheaper",
                "decides": "cheaper_alternatives (same must-haves and size)",
            },
            {
                "when": "other objections",
                "decides": "objection_evidence (sales intelligence + facts)",
            },
            {
                "when": "compare (two shortlist positions)",
                "decides": "comparison, or reference_ambiguous",
            },
            {"when": "visit a property", "decides": "visit_slots_available (preference applied)"},
            {
                "when": "question about a property",
                "decides": "property_facts (+ nearby, lift, parking...)",
            },
            {
                "when": "company or process question",
                "decides": "verified_answer / sources_disagree / no_verified_answer",
            },
            {
                "when": "search or new requirement",
                "decides": "matches_found / no_property_meets_requirements / requirements_incomplete",
            },
        ],
        "sales_archetypes": {k: len(v) for k, v in si.ARCHETYPES.items()},
    }


# ----------------------------------------------------------------------------- RAG


@router.get("/rag")
async def rag_status(db: Db, _: Annotated[CurrentUser, Depends(require("knowledge.read"))]) -> dict:
    from app.rag import embeddings

    model = await db.scalar(
        select(RagModel)
        .where(RagModel.active.is_(True))
        .order_by(RagModel.created_at.desc())
        .limit(1)
    )
    chunks = await db.scalar(select(func.count()).select_from(KnowledgeChunk)) or 0
    embedded = (
        await db.scalar(
            select(func.count())
            .select_from(KnowledgeChunk)
            .where(KnowledgeChunk.embedding_json.is_not(None))
        )
        or 0
    )
    docs = dict(
        (
            await db.execute(
                select(KnowledgeDocument.status, func.count()).group_by(KnowledgeDocument.status)
            )
        ).all()
    )
    decisions = dict(
        (
            await db.execute(
                select(EvidenceRecord.decision, func.count()).group_by(EvidenceRecord.decision)
            )
        ).all()
    )
    return {
        "model": {
            "name": model.name,
            "dims": model.dims,
            "trained_on_chunks": model.chunks,
            "trained_at": model.created_at.isoformat(),
        }
        if model
        else None,
        "vector_index": "pgvector (HNSW, cosine)"
        if await embeddings.has_vector_column(db)
        else "cosine over stored vectors",
        "chunks": chunks,
        "embedded": embedded,
        "documents_by_status": docs,
        "decisions": decisions,
        "metrics": await rag_metrics(db),
    }


async def rag_metrics(db: AsyncSession) -> dict[str, Any] | None:
    """From the latest results of the knowledge scenarios (see app/rag/scenarios.py)."""
    # The latest run that tested knowledge scenarios (result ids are UUIDs, not time-ordered).
    run_id = await db.scalar(
        select(ScenarioResult.run_id)
        .join(Scenario, Scenario.id == ScenarioResult.scenario_id)
        .join(ScenarioRun, ScenarioRun.id == ScenarioResult.run_id)
        .where(Scenario.category == "knowledge_documentation")
        .order_by(ScenarioRun.started_at.desc())
        .limit(1)
    )
    if run_id is None:
        return None
    rows = (
        await db.execute(
            select(Scenario.context, ScenarioResult.detail)
            .join(ScenarioResult, ScenarioResult.scenario_id == Scenario.id)
            .where(
                Scenario.category == "knowledge_documentation",
                ScenarioResult.run_id == run_id,
            )
        )
    ).all()
    if not rows:
        return None
    answerable = [
        d
        for c, d in rows
        if c.get("documents")
        in ("verified", "multi_part", "property_specific", "hinglish", "rephrased")
    ]
    withhold = [
        d for c, d in rows if c.get("documents") in ("pending_only", "outdated", "unknown_topic")
    ]
    conflict = [d for c, d in rows if c.get("documents") == "conflicting"]

    def rate(items: list[dict], check: str) -> float | None:
        vals = [i["checks"][check] for i in items if check in (i.get("checks") or {})]
        return round(sum(vals) / len(vals), 3) if vals else None

    return {
        "retrieval_relevance": rate(answerable, "relevant_section"),
        "evidence_faithfulness": rate(answerable, "faithful"),
        "answered_when_answerable": rate(answerable, "answered"),
        "unsupported_answer_rate": (
            round(1 - rate(withhold, "withheld"), 3)
            if rate(withhold, "withheld") is not None
            else None
        ),
        "conflicts_detected": rate(conflict, "conflict_detected"),
        "cases": len(rows),
    }


class AskIn(BaseModel):
    question: str
    property_id: str | None = None


@router.post("/rag/ask")
async def rag_ask(
    body: AskIn, db: Db, _: Annotated[CurrentUser, Depends(require("knowledge.read"))]
) -> dict:
    from app.rag import retrieval

    prop = None
    if body.property_id:
        prop = await db.scalar(select(Property).where(Property.property_code == body.property_id))
    out = await retrieval.answer(db, body.question[:500], prop=prop, call_id="dashboard-test")
    await db.commit()
    return out


@router.post("/rag/rebuild")
async def rag_rebuild(
    db: Db, user: Annotated[CurrentUser, Depends(require("knowledge.manage"))]
) -> dict:
    from app.rag import embeddings

    out = await embeddings.rebuild(db)
    await record(db, user.member.email, "rag.rebuild", entity="rag", entity_id=None, detail=out)
    await db.commit()
    return out


@router.get("/rag/evidence")
async def rag_evidence(
    db: Db, _: Annotated[CurrentUser, Depends(require("knowledge.read"))]
) -> list[dict]:
    rows = await db.scalars(
        select(EvidenceRecord).order_by(EvidenceRecord.created_at.desc()).limit(50)
    )
    return [
        {
            "question": r.question,
            "decision": r.decision,
            "confidence": r.confidence,
            "passages": r.passages,
            "problems": r.problems,
            "call": r.vapi_call_id,
            "at": r.created_at.isoformat(),
        }
        for r in rows
    ]


# ----------------------------------------------------------------------------- lead scoring


@router.get("/lead-scoring")
async def lead_scoring(db: Db, _: Annotated[CurrentUser, Depends(require("leads.read"))]) -> dict:
    from app.crm import service as crm
    from app.crm.scoring import LABELS, MODEL_VERSION

    model = await crm.scoring_model(db)
    by_cat = dict(
        (
            await db.execute(
                select(Lead.temperature, func.count())
                .where(Lead.merged_into_id.is_(None))
                .group_by(Lead.temperature)
            )
        ).all()
    )
    engaged = (
        await db.scalar(
            select(func.count())
            .select_from(Lead)
            .where(Lead.merged_into_id.is_(None), Lead.status != "new")
        )
        or 0
    )
    serious = (
        await db.scalar(
            select(func.count())
            .select_from(Lead)
            .where(Lead.merged_into_id.is_(None), Lead.status != "new", Lead.temperature == "hot")
        )
        or 0
    )
    history = await db.scalar(select(func.count()).select_from(LeadScore)) or 0
    return {
        "model_version": MODEL_VERSION,
        "weights": model.weights,
        "thresholds": model.thresholds,
        "labels": LABELS,
        "by_category": by_cat,
        "funnel": {
            "engaged_prospects": engaged,
            "serious_buyers_hot": serious,
            "conversion": round(serious / engaged, 3) if engaged else None,
            "target_kpi": 0.8,
            "note": "Counted from stored classifications; the 80% figure is an ambitious "
            "target, not a result. Thresholds are never adjusted to meet it.",
        },
        "score_history_rows": history,
    }


class ScoringIn(BaseModel):
    weights: dict[str, int] | None = None
    thresholds: dict[str, int] | None = None


@router.put("/lead-scoring")
async def lead_scoring_update(
    body: ScoringIn, db: Db, user: Annotated[CurrentUser, Depends(require("settings.manage"))]
) -> dict:
    from app.crm.scoring import Model

    current = await db.get(Setting, "lead_scoring")
    value = dict(current.value) if current else {}
    if body.weights:
        value["weights"] = {**value.get("weights", {}), **body.weights}
    if body.thresholds:
        t = {**value.get("thresholds", {}), **body.thresholds}
        if t.get("hot", 75) <= t.get("warm", 45):
            raise HTTPException(400, "The hot threshold must be above the warm threshold")
        value["thresholds"] = t
    m = Model.from_setting(value)
    if sum(m.weights.values()) != 100:
        raise HTTPException(
            400, f"The weights must add up to 100 (they add up to {sum(m.weights.values())})"
        )
    if current is None:
        db.add(Setting(key="lead_scoring", value=value))
    else:
        current.value = value
    await record(
        db,
        user.member.email,
        "lead_scoring.update",
        entity="setting",
        entity_id="lead_scoring",
        detail=value,
    )
    await db.commit()
    return {"weights": m.weights, "thresholds": m.thresholds}


@router.post("/lead-scoring/rescore")
async def lead_scoring_rescore(
    db: Db, user: Annotated[CurrentUser, Depends(require("settings.manage"))]
) -> dict:
    from app.crm import service as crm

    n = 0
    for lead in (await db.scalars(select(Lead).where(Lead.merged_into_id.is_(None)))).unique():
        await crm.rescore(db, lead, actor=user.member.email)
        n += 1
    await record(
        db,
        user.member.email,
        "lead_scoring.rescore",
        entity="lead",
        entity_id=None,
        detail={"leads": n},
    )
    await db.commit()
    return {"rescored": n}


# ----------------------------------------------------------------------------- buyer context


@router.get("/leads/{lead_id}/context")
async def lead_context(
    lead_id: uuid.UUID, db: Db, _: Annotated[CurrentUser, Depends(require("leads.read"))]
) -> dict:
    from app.engine import buyer_context
    from app.models import Call

    lead = await db.get(Lead, lead_id)
    if lead is None:
        raise HTTPException(404, "Unknown lead")
    last = await db.scalar(
        select(Call).where(Call.lead_id == lead.id).order_by(Call.started_at.desc()).limit(1)
    )
    ctx = await buyer_context.build(db, lead, (last.state or {}) if last else {}, full=True)
    scores = await db.scalars(
        select(LeadScore)
        .where(LeadScore.lead_id == lead.id)
        .order_by(LeadScore.created_at.desc())
        .limit(10)
    )
    return {
        "context": ctx,
        "score_history": [
            {
                "score": s.score,
                "category": s.category,
                "at": s.created_at.isoformat(),
                "model": s.model_version,
            }
            for s in scores
        ],
    }
