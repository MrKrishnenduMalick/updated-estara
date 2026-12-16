"""Release 3: geospatial search, contextual conversation (specification section 17), budget
understanding, and Tara as the single conversational brain (the analysis never scripts her)."""

from __future__ import annotations

import json

from conftest import VAPI
from sqlalchemy import select

from app.engine import language as L
from app.engine import understand as U
from app.geo import service as geo
from app.models import Call, Property


async def turn(client, call_id: str, name: str, args: dict, n: int = 0) -> dict:  # noqa: ANN001
    body = {
        "message": {
            "type": "tool-calls",
            "call": {"id": call_id, "type": "webCall"},
            "toolCallList": [
                {
                    "id": f"{call_id}-{name}-{n}",
                    "type": "function",
                    "function": {"name": name, "arguments": args},
                }
            ],
        }
    }
    r = await client.post("/api/vapi/tools", json=body, headers=VAPI)
    assert r.status_code == 200
    return json.loads(r.json()["results"][0]["result"])


# ----------------------------------------------------------------------------- GPS


async def test_nearby_search_is_measured_sorted_and_labelled(seeded) -> None:  # noqa: ANN001
    p = await seeded.scalar(select(Property).where(Property.locality == "New Town").limit(1))
    out = await geo.property_nearby(seeded, p, categories=["hospital"], radius_km=5)
    assert out["ok"] and out["places"], out
    d = [x["distance_km"] for x in out["places"]]
    assert d == sorted(d) and max(d) <= 5
    assert all(x["category"] == "hospital" and x["synthetic"] for x in out["places"])
    assert out["synthetic_data"] and "synthetic" in out["disclosure"].lower()
    # The distance is the real great-circle distance between the stored coordinates.
    x = out["places"][0]
    km = geo.haversine_km(float(p.latitude), float(p.longitude), x["latitude"], x["longitude"])
    assert abs(km - x["distance_km"]) < 0.05


async def test_radius_filter_and_fallback_agree(seeded) -> None:  # noqa: ANN001
    p = await seeded.scalar(select(Property).where(Property.locality == "Salt Lake").limit(1))
    small = await geo.nearby(seeded, float(p.latitude), float(p.longitude), radius_km=0.8, limit=50)
    large = await geo.nearby(seeded, float(p.latitude), float(p.longitude), radius_km=3, limit=50)
    assert all(x["distance_km"] <= 0.8 for x in small) and len(large) >= len(small)
    postgis = await geo.has_postgis(seeded)
    geo._postgis = False  # the haversine path used without PostGIS
    try:
        fallback = await geo.nearby(
            seeded, float(p.latitude), float(p.longitude), radius_km=3, limit=50
        )
    finally:
        geo._postgis = None
    assert [x["place_id"] for x in fallback][:10] == [x["place_id"] for x in large][:10] or postgis
    assert all(
        abs(a["distance_km"] - b["distance_km"]) < 0.05
        for a, b in zip(fallback, large, strict=False)
    )


async def test_stored_nearest_facilities_match_the_places_table(seeded) -> None:  # noqa: ANN001
    p = await seeded.scalar(select(Property).where(Property.city == "Kolkata").limit(1))
    stored = {f["category"]: f for f in p.nearby_facilities}
    for cat in ("hospital", "school", "metro_station"):
        if cat in stored:
            live = await geo.nearest(seeded, float(p.latitude), float(p.longitude), cat)
            assert live and live["place_id"] == stored[cat]["place_id"]
            assert abs(live["distance_km"] - stored[cat]["distance_km"]) <= 0.06


async def test_find_nearby_places_tool_and_distance_tool(client, seeded) -> None:  # noqa: ANN001
    p = await seeded.scalar(select(Property).where(Property.locality == "Rajarhat").limit(1))
    out = await turn(
        client,
        "geo-1",
        "find_nearby_places",
        {"what": "hospital or metro", "property_id": p.property_code},
    )
    assert out["status"] == "ok" and out["synthetic_data"] is True
    assert {x["category"] for x in out["places"]} <= {"hospital", "metro_station"}
    near_area = await turn(
        client, "geo-1", "find_nearby_places", {"what": "school", "place": "New Town"}, 1
    )
    assert near_area["status"] == "ok" and "New Town" in near_area["near"]
    d = await turn(
        client,
        "geo-1",
        "distance_between_properties",
        {"property_a": p.property_code, "place": "New Town"},
    )
    assert d["status"] == "ok" and 0 < d["straight_line_km"] < 15


# ----------------------------------------------------------------------------- understanding


async def test_budget_expressions_become_structured(seeded) -> None:  # noqa: ANN001
    async def f(text: str) -> dict:
        return await U.facts(seeded, L.canonical(text))

    assert (await f("Around 50 lakh."))["budget_type"] == "preferred"
    r = await f("Between 70 and 90 lakh.")
    assert r["budget_min"] == "70 lakh" and r["budget"] == "90 lakh"
    assert (await f("Maximum 1 crore."))["budget_type"] == "maximum"
    stretch = await f("I can stretch to 1.2 crore if the property is worth it.")
    assert stretch["budget_type"] == "flexible"
    assert (await f("My budget is flexible."))["budget_type"] == "flexible"
    assert (await f("Show me something affordable."))["budget_segment"] == "affordable"
    lux = await f("I want a luxury property.")
    assert lux["budget_segment"] == "luxury" and "property_type" not in lux
    assert (await f("I can pay 30% upfront."))["down_payment_pct"] == 30
    assert (await f("I need a 3BHK in Kolkata within 90 lakh."))["budget_type"] == "maximum"
    hi = await f("मुझे कोलकाता में तीन BHK चाहिए, बजट डेढ़ करोड़ तक।")
    assert hi["budget"] == "1.5 crore" and hi["budget_type"] == "maximum"


async def test_the_new_town_example_is_understood(seeded) -> None:  # noqa: ANN001
    text = (
        "I have a budget of around ₹80 lakh. I want a 3BHK apartment near New Town because "
        "my workplace is nearby. My parents will also stay with me, so I need a lift, "
        "hospital access and a peaceful neighbourhood."
    )
    f = await U.facts(seeded, L.canonical(text))
    assert f["budget_type"] == "preferred" and "80" in f["budget"]
    assert f["bedrooms"] == 3 and f["property_type"] == "apartment"
    assert f["locality"] == "New Town" and f["purpose"] == "family_home"
    req = {r["key"]: r for r in f["requirements"]}
    assert req["lift"]["priority"] == "mandatory"
    assert req["workplace"]["value"] == "New Town"
    assert req["near_hospital"]["source"] == "explicit"
    assert req["quiet_area"]["priority"] == "strong"


async def test_a_workplace_is_not_a_place_to_buy_an_office(seeded) -> None:  # noqa: ANN001
    f = await U.facts(seeded, L.canonical("My office is in New Town."))
    assert "property_type" not in f and "locality" not in f
    assert f["requirements"][0]["key"] == "workplace"
    q = await U.facts(seeded, L.canonical("Does the second one have parking?"))
    assert "amenities" not in q and not q.get("requirements")  # a question, not a need


# ----------------------------------------------------------------------------- the conversation


async def test_context_is_kept_across_eight_turns(client, seeded) -> None:  # noqa: ANN001
    call = "ctx-17"
    n = iter(range(100))

    async def say(text: str) -> dict:
        return await turn(client, call, "analyze_buyer_turn", {"message": text}, next(n))

    o = await say("I need a 3BHK in Kolkata within 90 lakh.")
    assert o["outcome"] == "matches_found"
    for m in o["matches"]:
        assert m["within_budget"] is True and m["bedrooms"] == 3
    o = await say("It is for my family.")
    assert o["buyer_context"]["purpose"]["value"] == "family_home"
    o = await say("My office is in New Town.")
    ctx = o["buyer_context"]
    assert ctx["location"]["cities"] == ["Kolkata"] and ctx["budget"]["maximum"] == "₹90 L"
    assert ctx["important_places"][0]["place"] == "New Town"
    assert any("New Town" in s for s in o["matches"][0]["satisfied"])  # nearest first
    o = await say("Show me something near a hospital.")
    assert o["outcome"] == "matches_found"  # the same search, now near a hospital
    assert any(r["key"] == "near_hospital" for r in o["buyer_context"]["requirements"])
    assert all(m["bedrooms"] == 3 and m["within_budget"] for m in o["matches"])
    first_price = o["matches"][0]["price"]
    o = await say("What about a slightly cheaper property?")
    assert o["outcome"] == "cheaper_alternatives", o
    assert o["cheaper_than"]["price"] == first_price
    assert all(m["bedrooms"] == 3 for m in o["matches"])  # same size, lower price
    shortlist = [x["property_id"] for x in o["buyer_context"]["shortlist"]]
    held = (await seeded.scalar(select(Call).where(Call.vapi_call_id == call))).state
    assert shortlist == [x["code"] for x in held["shortlist"]]  # Tara sees the engine's list
    o = await say("Compare the first and third options.")
    if len(shortlist) >= 3:
        assert o["outcome"] == "comparison"
        assert {shortlist[0], shortlist[2]} <= set(o["properties"])
    else:
        assert o["outcome"] == "reference_ambiguous"
    o = await say("Does the second one have parking?")
    assert o["outcome"] == "property_facts" and o["resolved"]["property_id"] == shortlist[1]
    assert "parking" in " ".join(o["facts"]).lower() and o["property"]["parking"] is not None
    o = await say("Can I visit it this weekend?")
    assert o["outcome"] == "visit_slots_available" and o["slots"]
    assert o["resolved"]["property_id"] == shortlist[1]
    assert any("not confirmed" in c for c in o["constraints"])


async def test_the_analysis_never_scripts_tara(client, seeded) -> None:  # noqa: ANN001
    out = await turn(
        client,
        "noscript",
        "analyze_buyer_turn",
        {"message": "Hi, I'm looking for a flat in Kolkata"},
    )
    assert not {"say", "next_question", "next_action", "question"} & set(out)
    assert "you decide" in out["how_to_use"].lower()
    assert {m["information"] for m in out["missing_information"]} >= {"budget"}
