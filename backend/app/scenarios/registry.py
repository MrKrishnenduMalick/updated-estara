# ruff: noqa: E501
"""The scenario registry: the library in the database, with versions, activation, editing,
search, runs and reports.

- sync(): writes the generated library. New scenarios get version 1; a generated scenario
  whose content changed gets a new version; a scenario staff edited is never overwritten;
  generated codes the generator no longer produces are deactivated (not deleted).
- edit(): staff change a scenario's wording, expectations or activation; each change is a
  new version with the previous one kept in scenario_versions.
- run(): executes scenarios (all active, a category, or chosen codes), one result row each.
- report(): totals, unique and duplicate signatures, executable, tested, passing, failing,
  and coverage by category, all counted from the stored rows."""

from __future__ import annotations

import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Scenario, ScenarioResult, ScenarioRun, ScenarioVersion
from app.scenarios import executor, generator

FIELDS = (
    "category",
    "subcategory",
    "title",
    "utterance",
    "alternatives",
    "intent",
    "context",
    "conditions",
    "branches",
    "required_data",
    "tools",
    "expected",
    "evidence",
    "crm_updates",
    "memory_updates",
    "fallback",
    "test",
    "signature",
)
EDITABLE = (
    "title",
    "utterance",
    "alternatives",
    "expected",
    "conditions",
    "branches",
    "fallback",
    "active",
)
KINDS = {"turn", "tool", "fault", "score", "returning", "rag"}


def _data(s: Scenario) -> dict[str, Any]:
    return {f: getattr(s, f) for f in (*FIELDS, "code", "version", "active", "source")}


async def sync(db: AsyncSession, dataset: Path, *, actor: str = "system") -> dict[str, Any]:
    library = generator.generate(dataset)
    existing = {s.code: s for s in await db.scalars(select(Scenario))}
    created = updated = kept_manual = 0
    produced = set()
    for item in library:
        produced.add(item["code"])
        row = existing.get(item["code"])
        if row is None:
            row = Scenario(
                code=item["code"],
                version=1,
                active=True,
                source="generated",
                updated_by=actor,
                **{f: item[f] for f in FIELDS},
            )
            db.add(row)
            await db.flush()
            db.add(
                ScenarioVersion(scenario_id=row.id, version=1, data=_data(row), changed_by=actor)
            )
            created += 1
        elif row.source != "generated":
            kept_manual += 1
        elif any(getattr(row, f) != item[f] for f in FIELDS):
            for f in FIELDS:
                setattr(row, f, item[f])
            row.version += 1
            row.updated_by = actor
            await db.flush()
            db.add(
                ScenarioVersion(
                    scenario_id=row.id, version=row.version, data=_data(row), changed_by=actor
                )
            )
            updated += 1
    retired = 0
    for code, row in existing.items():
        if code not in produced and row.source == "generated" and row.active:
            row.active = False
            retired += 1
    await db.flush()
    return {
        "generated": len(library),
        "created": created,
        "updated": updated,
        "kept_staff_edits": kept_manual,
        "deactivated": retired,
    }


async def edit(db: AsyncSession, code: str, values: dict[str, Any], *, actor: str) -> Scenario:
    row = await db.scalar(select(Scenario).where(Scenario.code == code))
    if row is None:
        raise KeyError(code)
    changed = False
    for k, v in values.items():
        if k in EDITABLE and getattr(row, k) != v:
            setattr(row, k, v)
            changed = True
    if changed:
        row.signature = generator.signature(_data(row))
        row.version += 1
        row.source = "manual"
        row.updated_by = actor
        await db.flush()
        db.add(
            ScenarioVersion(
                scenario_id=row.id, version=row.version, data=_data(row), changed_by=actor
            )
        )
    return row


async def search(
    db: AsyncSession,
    *,
    q: str | None = None,
    category: str | None = None,
    active: bool | None = None,
    result: str | None = None,
    page: int = 1,
    page_size: int = 50,
) -> tuple[list[Scenario], int]:
    stmt = select(Scenario)
    if q:
        like = f"%{q}%"
        stmt = stmt.where(
            Scenario.code.ilike(like)
            | Scenario.title.ilike(like)
            | Scenario.utterance.ilike(like)
            | Scenario.subcategory.ilike(like)
        )
    if category:
        stmt = stmt.where(Scenario.category == category)
    if active is not None:
        stmt = stmt.where(Scenario.active.is_(active))
    if result:
        stmt = stmt.where(Scenario.last_result == (None if result == "untested" else result))
    total = await db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = list(
        await db.scalars(
            stmt.order_by(Scenario.code).offset((page - 1) * page_size).limit(page_size)
        )
    )
    return rows, total


async def run(
    db: AsyncSession,
    *,
    actor: str,
    category: str | None = None,
    codes: list[str] | None = None,
    limit: int | None = None,
    commit_every: int = 50,
    progress: Any = None,
) -> ScenarioRun:
    stmt = select(Scenario).where(Scenario.active.is_(True))
    if category:
        stmt = stmt.where(Scenario.category == category)
    if codes:
        stmt = stmt.where(Scenario.code.in_(codes))
    scenarios = list(await db.scalars(stmt.order_by(Scenario.code)))
    if limit:
        scenarios = scenarios[:limit]
    rec = ScenarioRun(
        actor=actor,
        scope={"category": category, "codes": codes, "limit": limit},
        total=len(scenarios),
    )
    db.add(rec)
    await db.commit()
    t0 = time.perf_counter()
    for i, s in enumerate(scenarios):
        spec = {
            "code": s.code,
            "category": s.category,
            "subcategory": s.subcategory,
            "utterance": s.utterance,
            "intent": s.intent,
            "context": s.context,
            "expected": s.expected,
            "test": s.test,
            "tools": s.tools,
        }
        out = await executor.run_one(db, spec)
        db.add(
            ScenarioResult(
                run_id=rec.id,
                scenario_id=s.id,
                result=out["result"],
                detail={"problems": out["problems"], "checks": out["checks"]},
                ms=out["ms"],
            )
        )
        s.last_result, s.last_run_at = out["result"], datetime.now(UTC)
        key = {"pass": "passed", "fail": "failed", "error": "errored"}.get(out["result"])
        if key:
            setattr(rec, key, getattr(rec, key) + 1)
        if (i + 1) % commit_every == 0:
            rec.duration_ms = int((time.perf_counter() - t0) * 1000)
            await db.commit()
            if progress:
                await progress(i + 1, len(scenarios))
    rec.duration_ms = int((time.perf_counter() - t0) * 1000)
    rec.finished_at = datetime.now(UTC)
    rec.summary = {"skipped": len(scenarios) - rec.passed - rec.failed - rec.errored}
    await db.commit()
    return rec


async def report(db: AsyncSession) -> dict[str, Any]:
    total = await db.scalar(select(func.count()).select_from(Scenario)) or 0
    active = (
        await db.scalar(select(func.count()).select_from(Scenario).where(Scenario.active.is_(True)))
        or 0
    )
    unique = (
        await db.scalar(
            select(func.count(func.distinct(Scenario.signature))).where(Scenario.active.is_(True))
        )
        or 0
    )
    dup_q = (
        select(Scenario.signature, func.count().label("n"))
        .where(Scenario.active.is_(True))
        .group_by(Scenario.signature)
        .having(func.count() > 1)
        .subquery()
    )
    duplicates = await db.scalar(select(func.coalesce(func.sum(dup_q.c.n - 1), 0))) or 0
    wording_reuse = await db.scalar(
        select(
            func.coalesce(
                func.sum(
                    select(func.count().label("n"))
                    .where(Scenario.active.is_(True))
                    .group_by(Scenario.category, Scenario.utterance)
                    .having(func.count() > 1)
                    .subquery()
                    .c.n
                ),
                0,
            )
        )
    )
    rows = (
        await db.execute(
            select(Scenario.category, Scenario.last_result, func.count())
            .where(Scenario.active.is_(True))
            .group_by(Scenario.category, Scenario.last_result)
        )
    ).all()
    cats: dict[str, dict[str, int]] = {}
    for cat, res, n in rows:
        d = cats.setdefault(
            cat,
            {
                "total": 0,
                "target": generator.TARGETS.get(cat, 0),
                "pass": 0,
                "fail": 0,
                "error": 0,
                "skip": 0,
                "untested": 0,
            },
        )
        d["total"] += n
        d[res or "untested"] += n
    executable = (
        await db.scalar(
            select(func.count())
            .select_from(Scenario)
            .where(Scenario.active.is_(True), Scenario.test["kind"].astext.in_(list(KINDS)))
        )
        or 0
    )
    tested = sum(d["pass"] + d["fail"] + d["error"] for d in cats.values())
    last = await db.scalar(select(ScenarioRun).order_by(ScenarioRun.started_at.desc()).limit(1))
    return {
        "total": total,
        "active": active,
        "unique_signatures": unique,
        "duplicate_scenarios": int(duplicates),
        "utterances_reused_in_other_situations": int(wording_reuse or 0),
        "executable": executable,
        "tested": tested,
        "passing": sum(d["pass"] for d in cats.values()),
        "failing": sum(d["fail"] + d["error"] for d in cats.values()),
        "skipped": sum(d["skip"] for d in cats.values()),
        "untested": sum(d["untested"] for d in cats.values()),
        "by_category": dict(sorted(cats.items())),
        "targets_total": sum(generator.TARGETS.values()),
        "last_run": {
            "id": str(last.id),
            "started_at": last.started_at.isoformat(),
            "finished_at": last.finished_at.isoformat() if last.finished_at else None,
            "total": last.total,
            "passed": last.passed,
            "failed": last.failed,
            "errored": last.errored,
            "duration_ms": last.duration_ms,
        }
        if last
        else None,
    }


async def deactivate(db: AsyncSession, codes: list[str], *, actor: str) -> int:
    res = await db.execute(
        update(Scenario).where(Scenario.code.in_(codes)).values(active=False, updated_by=actor)
    )
    return res.rowcount or 0
