"""Sync the scenario library into the database, run every active scenario, and write
docs/SCENARIO_REPORT.md from the stored results.

    cd backend && python ../scripts/run_scenarios.py [--category gps_location] [--limit 200]

Needs a database with the demo data loaded (python -m app.demo.seed). Every scenario runs in a
savepoint that is rolled back, so the data is not changed. A full run of 5,500 scenarios takes
about 10-15 minutes on a laptop-class machine."""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from sqlalchemy import select  # noqa: E402

from app.db import sessionmaker  # noqa: E402
from app.models import Scenario, ScenarioResult  # noqa: E402
from app.scenarios import generator, registry  # noqa: E402


async def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--category")
    ap.add_argument("--limit", type=int)
    args = ap.parse_args()
    async with sessionmaker()() as db:
        synced = await registry.sync(db, ROOT / "dataset" / "ESTARA_DEMO_DATA", actor="script")
        await db.commit()
        print("[scenarios] sync:", synced)

        async def progress(done: int, total: int) -> None:
            print(f"[scenarios] {done}/{total}", flush=True)

        run = await registry.run(db, actor="script", category=args.category, limit=args.limit,
                                 progress=progress)
        rep = await registry.report(db)
        fails = (await db.execute(
            select(Scenario.code, Scenario.category, Scenario.utterance, ScenarioResult.detail,
                   ScenarioResult.result)
            .join(ScenarioResult, ScenarioResult.scenario_id == Scenario.id)
            .where(ScenarioResult.run_id == run.id,
                   ScenarioResult.result.in_(["fail", "error"]))
            .order_by(Scenario.code).limit(60))).all()
    write_report(rep, run, fails)
    print(json.dumps({k: rep[k] for k in ("total", "unique_signatures", "duplicate_scenarios",
                                          "executable", "tested", "passing", "failing",
                                          "skipped")}))
    return 0


def write_report(rep: dict, run: object, fails: list) -> None:
    rows = "\n".join(
        f"| {c} | {d['target']} | {d['total']} | {d['pass']} | {d['fail'] + d['error']} | "
        f"{d['skip']} | {d['untested']} |" for c, d in rep["by_category"].items())
    fail_rows = "\n".join(
        f"| {code} | {cat} | {utt[:70].replace('|', '/')} | "
        f"{'; '.join(det.get('problems', []))[:160].replace('|', '/')} |"
        for code, cat, utt, det, _res in fails) or "| none | | | |"
    md = f"""# Scenario library: execution report

Generated {datetime.now(UTC):%Y-%m-%d %H:%M} UTC from the stored results of run
`{run.id}` ({run.total} scenarios, {run.duration_ms / 1000:.0f} s). Re-create with
`cd backend && python ../scripts/run_scenarios.py` (see SETUP_GUIDE.md, section 7).

| Measure | Count |
|---|---|
| Scenarios in the library | {rep['total']} (targets total {rep['targets_total']}) |
| Unique decision signatures (active) | {rep['unique_signatures']} |
| Duplicate scenarios (same situation and expected result) | {rep['duplicate_scenarios']} |
| Utterances reused in a different situation | {rep['utterances_reused_in_other_situations']} |
| Executable (an automated test exists) | {rep['executable']} |
| Tested in the last run | {rep['tested']} |
| Passing | {rep['passing']} |
| Failing (fail or error) | {rep['failing']} |
| Skipped (data not loaded) | {rep['skipped']} |

A duplicate is a scenario with the same situation and the same expected decision as another
one, whatever its wording. Reusing an utterance in a different situation (the same words with
and without a shortlist, from a verified and an unverified caller) is not duplication: the
decision differs.

## Coverage by category

| Category | Target | Scenarios | Pass | Fail | Skipped | Untested |
|---|---|---|---|---|---|---|
{rows}

## Failing scenarios (first 60)

| Code | Category | Utterance | Problems |
|---|---|---|---|
{fail_rows}

## What a pass means

Each scenario runs through the real gateway path (`gateway.run_tool`), the engine and the
database, inside a savepoint that is rolled back. Checks use independent oracles where they
exist: SQL over the property table (search and must-have matching), straight-line distance
over the places table (GPS), the specification's scoring arithmetic (readiness), the answer
validator over database evidence (no unsupported facts), and the knowledge documents' own
sections and key facts (RAG). The language model (Tara) is not part of these tests: they prove
the backend's decisions and evidence, not how Tara phrases them on a live call.
"""
    (ROOT / "docs" / "SCENARIO_REPORT.md").write_text(md, encoding="utf-8")


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
