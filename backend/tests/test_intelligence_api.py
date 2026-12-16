"""Dashboard API for the release 3 sections, called as the dashboard calls them: dataset
validation, GPS, scenario registry (sync, search, edit with versions, run), decision tree, RAG,
lead scoring and buyer context. Runs on the Kolkata + Howrah slice."""

import asyncio
import json

from conftest import ADMIN, AGENT, MANAGER, VAPI, login, vapi_message
from sqlalchemy import select

from app.models import Lead, Scenario, ScenarioVersion


async def test_dataset_and_geo_routes(client, seeded) -> None:  # noqa: ANN001
    h = await login(client, ADMIN)
    stats = (await client.get("/api/admin/dataset", headers=h)).json()["stats"]
    assert stats["total"] > 0 and stats["duplicate_records"] == 0
    v = (await client.post("/api/admin/dataset/validate", headers=h)).json()
    assert v["checks"] and {c["check"] for c in v["checks"]} >= {"Property codes unique"}
    # The slice holds a few hundred records, so the 2,500 check fails honestly here.
    assert next(c for c in v["checks"] if c["check"].startswith("At least"))["ok"] is False
    assert (await client.get("/api/admin/dataset", headers=h)).json()["last_validation"]
    geo = (await client.get("/api/admin/geo", headers=h)).json()
    assert geo["places"] > 0 and "Synthetic" in geo["synthetic_note"]
    near = await client.get(
        "/api/admin/geo/nearby", headers=h, params={"place": "Salt Lake", "what": "hospital"}
    )
    assert near.status_code == 200
    assert all(p["synthetic"] for p in near.json()["places"])
    d = await client.get(
        "/api/admin/geo/distance",
        headers=h,
        params={"a": "EST-IN-KOL-0001", "b": "EST-IN-KOL-0002"},
    )
    assert d.status_code == 200 and d.json()["straight_line_km"] >= 0


async def test_scenario_registry_routes(client, seeded) -> None:  # noqa: ANN001
    h = await login(client, ADMIN)
    synced = (await client.post("/api/admin/scenarios/sync", headers=h)).json()
    assert synced["created"] == 5500
    rep = (await client.get("/api/admin/scenarios/report", headers=h)).json()
    assert rep["total"] == 5500 and rep["duplicate_scenarios"] == 0 and rep["tested"] == 0
    found = (await client.get("/api/admin/scenarios", headers=h, params={"q": "hospital"})).json()
    assert found["total"] > 0
    code = found["items"][0]["code"]
    r = await client.patch(
        f"/api/admin/scenarios/{code}", headers=h, json={"title": "Edited", "active": False}
    )
    assert r.status_code == 200 and r.json()["version"] == 2 and r.json()["active"] is False
    s = await seeded.scalar(select(Scenario).where(Scenario.code == code))
    versions = await seeded.scalars(
        select(ScenarioVersion).where(ScenarioVersion.scenario_id == s.id)
    )
    assert len(list(versions)) == 2
    detail = (await client.get(f"/api/admin/scenarios/{code}", headers=h)).json()
    assert detail["title"] == "Edited" and len(detail["versions"]) == 2
    # Agents can read the library but not change it.
    agent = await login(client, AGENT)
    assert (
        await client.patch(f"/api/admin/scenarios/{code}", headers=agent, json={})
    ).status_code == 403
    tree = (await client.get("/api/admin/decision-tree", headers=h)).json()
    assert tree["branches"] and tree["priority"] and tree["outcomes"]
    run = await client.post(
        "/api/admin/scenarios/run", headers=h, json={"category": "budget_qualification", "limit": 3}
    )
    assert run.json()["started"] is True
    for _ in range(60):
        runs = (await client.get("/api/admin/scenarios/runs", headers=h)).json()
        if runs and runs[0]["finished_at"]:
            break
        await asyncio.sleep(0.5)
    assert runs[0]["total"] == 3 and runs[0]["passed"] + runs[0]["failed"] + runs[0]["errored"] <= 3


async def test_rag_scoring_and_context_routes(client, seeded) -> None:  # noqa: ANN001
    h = await login(client, ADMIN)
    rag = (await client.get("/api/admin/rag", headers=h)).json()
    assert "vector_index" in rag and "decisions" in rag
    ask = await client.post(
        "/api/admin/rag/ask", headers=h, json={"question": "Is there a moon base?"}
    )
    assert ask.json()["status"] == "not_found"  # fail closed
    sc = (await client.get("/api/admin/lead-scoring", headers=h)).json()
    assert sum(sc["weights"].values()) == 100 and sc["thresholds"] == {"hot": 75, "warm": 45}
    bad = await client.put(
        "/api/admin/lead-scoring", headers=h, json={"weights": {"engagement": 30}}
    )
    assert bad.status_code == 400  # the weights must still add up to 100
    manager = await login(client, MANAGER)
    assert (
        await client.put(
            "/api/admin/lead-scoring", headers=manager, json={"thresholds": {"hot": 80}}
        )
    ).status_code == 403
    ok = await client.put(
        "/api/admin/lead-scoring", headers=h, json={"thresholds": {"hot": 80, "warm": 50}}
    )
    assert ok.json()["thresholds"] == {"hot": 80, "warm": 50}
    body = vapi_message(
        "ctx-1",
        ("ctx-t1", "analyze_buyer_turn", {"message": "3 BHK in Salt Lake within 1.6 crore"}),
    )
    r = await client.post("/api/vapi/tools", json=body, headers=VAPI)
    assert json.loads(r.json()["results"][0]["result"])["outcome"]
    assert (await client.post("/api/admin/lead-scoring/rescore", headers=h)).json()["rescored"] > 0
    lead = await seeded.scalar(select(Lead).limit(1))
    ctx = (await client.get(f"/api/admin/leads/{lead.id}/context", headers=h)).json()
    assert "budget" in ctx["context"] and isinstance(ctx["score_history"], list)
