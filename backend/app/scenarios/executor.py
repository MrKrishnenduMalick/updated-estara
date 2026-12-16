# ruff: noqa: E501
"""Scenario executor: runs scenarios through the real gateway path and judges the results.

Every scenario runs inside a database savepoint that is rolled back afterwards, so nothing it
creates (leads, calls, visits, documents) survives. Tool calls go through gateway.run_tool,
the same function Vapi's requests reach (argument validation, error handling, logging).

Results are judged by checks named in the scenario's `expected`. Where a check needs a correct
answer, it comes from an oracle independent of the engine: SQL over the properties table,
straight-line distance over the places table, the specification's scoring arithmetic (in
generator.expected_score), and the answer validator over database evidence."""

from __future__ import annotations

import json
import time
import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.crm import service as crm
from app.engine import validate as V
from app.geo import service as geo
from app.models import (
    BuyerPreferences,
    Call,
    Lead,
    LeadProperty,
    NearbyPlace,
    Property,
    Scenario,
    SiteVisit,
)
from app.parsing import parse_amount
from app.scenarios.generator import SETUP
from app.vapi import gateway

LIVE = ("available", "limited")
SAME_TYPE = {"flat": {"flat", "apartment"}, "apartment": {"apartment", "flat"}}


class Skip(Exception):  # noqa: N818
    """The data this scenario needs is not loaded (e.g. a city outside the test slice)."""


class Run:
    def __init__(self, db: AsyncSession, scenario: Scenario | dict[str, Any]) -> None:
        self.db = db
        self.s = scenario if isinstance(scenario, dict) else _as_dict(scenario)
        self.call: Call | None = None
        self.lead: Lead | None = None
        self.n = 0
        self.shortlist_before: list[str] = []
        self.problems: list[str] = []
        self.checks: dict[str, bool] = {}

    def check(self, name: str, ok: bool, detail: str = "") -> None:
        self.checks[name] = bool(ok)
        if not ok:
            self.problems.append(f"{name}: {detail}"[:400])

    async def new_call(self, *, channel: str = "web", number: str | None = None) -> Call:
        call = Call(
            vapi_call_id=f"scn-{self.s['code']}-{uuid.uuid4().hex[:8]}",
            channel=channel,
            caller_number=number,
            data_source="demo",
        )
        self.db.add(call)
        await self.db.flush()
        self.call = call
        return call

    async def tool(self, name: str, args: dict[str, Any]) -> dict[str, Any]:
        assert self.call is not None
        self.n += 1
        return await gateway.run_tool(self.db, self.call, f"t{self.n}", name, args)

    async def say(self, text: str) -> dict[str, Any]:
        return await self.tool("analyze_buyer_turn", {"message": text})

    async def current_lead(self) -> Lead | None:
        if self.call is None or self.call.lead_id is None:
            return None
        return await self.db.get(Lead, self.call.lead_id)


def _as_dict(s: Scenario) -> dict[str, Any]:
    return {
        c: getattr(s, c)
        for c in (
            "code",
            "category",
            "subcategory",
            "utterance",
            "intent",
            "context",
            "expected",
            "test",
            "tools",
        )
    }


# ----------------------------------------------------------------------------- setup


async def _city_loaded(db: AsyncSession, city: str | None) -> None:
    if city and not await db.scalar(select(Property.id).where(Property.city == city).limit(1)):
        raise Skip(f"no properties for {city} in this database")


async def _setup_turns(r: Run) -> None:
    ctx = r.s["context"]
    turns = list(SETUP.get(ctx.get("setup") or "", [])) + list(ctx.get("setup_turns") or [])
    for t in turns:
        await r.say(t)
    if turns:
        r.shortlist_before = [x["code"] for x in (r.call.state or {}).get("shortlist", [])]


async def _known_profile(r: Run) -> None:
    """buyer_discovery: what is already known before the turn."""
    known = r.s["context"].get("known") or []
    if not known:
        return
    city = r.s["context"].get("city") or "Kolkata"
    await r.tool(
        "update_buyer_profile",
        {
            **({"city": city} if "location" in known else {}),
            **({"budget": "1.6 crore", "budget_type": "maximum"} if "budget" in known else {}),
            **({"bedrooms": 3} if "bedrooms" in known else {}),
            **({"purpose": "family_home"} if "purpose" in known else {}),
        },
    )


async def _returning(r: Run) -> dict[str, Any]:
    ctx = r.s["context"]
    ident = ctx["identity"]
    phone = "+919830012345"
    props = list(
        await r.db.scalars(
            select(Property)
            .where(Property.city == "Kolkata", Property.availability.in_(LIVE))
            .order_by(Property.property_code)
            .limit(3)
        )
    )
    if len(props) < 3:
        raise Skip("needs Kolkata properties")
    lead = Lead(
        full_name="Asha Roy",
        phone=phone,
        status="contacted",
        data_source="demo",
        preferences=BuyerPreferences(
            cities=["Kolkata"],
            bedrooms_min=3,
            budget_amount=Decimal("16000000"),
            budget_currency="INR",
            budget_type="maximum",
        ),
    )
    r.db.add(lead)
    await r.db.flush()
    if ctx["prior_shortlist"]:
        prev = Call(
            vapi_call_id=f"scn-prev-{uuid.uuid4().hex[:8]}",
            channel="phone",
            caller_number=phone,
            lead_id=lead.id,
            data_source="demo",
            started_at=datetime.now(UTC) - timedelta(days=3),
            state={
                "shortlist": [{"code": p.property_code, "name": p.name} for p in props[:2]],
                "active": props[0].property_code,
            },
        )
        r.db.add(prev)
        for p in props[:2]:
            r.db.add(LeadProperty(lead_id=lead.id, property_id=p.id, relation="recommended"))
    if ctx.get("prior_visit"):
        r.db.add(
            SiteVisit(
                lead_id=lead.id,
                property_id=props[0].id,
                project_id=props[0].project_id,
                status="requested",
                created_by="ai",
                data_source="demo",
                scheduled_at=datetime.now(UTC) + timedelta(days=2),
            )
        )
    await r.db.flush()
    if ident == "caller_id":
        await r.new_call(channel="phone", number=phone)
    else:
        await r.new_call()
        if ident == "phone_and_name":
            await r.tool("identify_buyer", {"phone": phone, "name": "Asha Roy"})
        elif ident == "phone_wrong_name":
            await r.tool("identify_buyer", {"phone": phone, "name": "Rahul Mehta"})
    return {"prior": [p.property_code for p in props[:2]]}


# ----------------------------------------------------------------------------- oracles


def _inr(v: Any) -> float:
    return float(v or 0)


async def _props(db: AsyncSession, codes: list[str]) -> list[Property]:
    if not codes:
        return []
    return list(
        (await db.scalars(select(Property).where(Property.property_code.in_(codes)))).unique()
    )


def _meets(p: Property, cons: dict[str, Any]) -> bool:
    fac = {
        f.get("category"): f.get("distance_km")
        for f in p.nearby_facilities or []
        if isinstance(f, dict)
    }
    for c in cons.values():
        if "near" in c:
            cat, km = c["near"]
            d = fac.get(cat)
            if d is None or d > km:
                return False
        if c.get("lift") and not p.has_lift:
            return False
        if c.get("quiet") and p.neighbourhood_character != "quiet":
            return False
        if c.get("parking") and not (p.parking or 0) > 0:
            return False
        if c.get("ready") and p.construction_status != "ready":
            return False
    return True


async def _oracle_candidates(db: AsyncSession, city: str, cap_inr: float) -> list[Property]:
    return list(
        (
            await db.scalars(
                select(Property).where(
                    Property.city == city,
                    Property.listing_type == "sale",
                    Property.availability.in_(LIVE),
                    Property.price_inr <= cap_inr,
                )
            )
        ).unique()
    )


async def _evidence(r: Run, out: dict[str, Any]) -> V.Evidence:
    ev = V.Evidence()
    codes = set(out.get("properties") or [])
    for m in out.get("matches") or []:
        if isinstance(m, dict) and m.get("property_id"):
            codes.add(m["property_id"])
    for p in await _props(r.db, list(codes)):
        ev.add_property(p)
    lead = await r.current_lead()
    if lead is not None:
        ev.texts.extend(str(v) for v in crm.profile_text(lead).values())
        b = await crm.buyer_for(r.db, lead)
        if b.budget_type in ("maximum", "fixed") and b.cap() is not None:
            ev.cap, ev.cap_currency = b.cap(), b.currency
        v = await r.db.scalar(
            select(SiteVisit)
            .where(SiteVisit.lead_id == lead.id)
            .order_by(SiteVisit.created_at.desc())
            .limit(1)
        )
        ev.visit_status = v.status if v else None
        if v is not None and v.scheduled_at is not None:
            from app.visits import service as visits

            vp = await r.db.get(Property, v.property_id) if v.property_id else None
            ev.texts.append(visits.label(v.scheduled_at, vp.city if vp else None))
            if vp is not None:
                ev.add_property(vp)
    ev.texts.extend(s.get("time", "") for s in out.get("slots") or [] if isinstance(s, dict))
    for key in ("cheaper_than",):
        if isinstance(out.get(key), dict):
            ev.texts.append(str(out[key].get("price")))
    faq = out.get("faq")
    if faq:
        ev.texts.append(str(faq))
    return ev


# ----------------------------------------------------------------------------- judging


async def judge(r: Run, out: dict[str, Any], extra: dict[str, Any]) -> None:  # noqa: C901
    e = r.s["expected"]
    db = r.db
    lead = await r.current_lead()
    prefs = crm.prefs(lead) if lead else None
    outcome = out.get("outcome")
    if "outcome_in" in e:
        r.check("outcome", outcome in e["outcome_in"], f"got {outcome}, expected {e['outcome_in']}")
    if e.get("language"):
        got = (out.get("understood") or {}).get("language")
        want = {"hinglish": {"hinglish"}, "hi": {"hi"}, "bn": {"bn", "banglish"}}.get(
            e["language"], {e["language"]}
        )
        r.check("language", got in want, f"got {got}")
    if e.get("no_unsupported_facts") and out.get("facts"):
        v = V.validate(" ".join(out["facts"]), await _evidence(r, out))
        r.check("facts_supported", v.ok, "; ".join(v.problems[:3]))
    for phrase in e.get("facts_never") or []:
        txt = " ".join(out.get("facts") or []).lower()
        r.check(f"never '{phrase}'", phrase.lower() not in txt, txt[:160])
    if "missing_exact" in e:
        got = sorted(m["information"] for m in out.get("missing_information") or [])
        r.check(
            "missing_information",
            got == sorted(e["missing_exact"]),
            f"got {got}, expected {sorted(e['missing_exact'])}",
        )
    if "requirement" in e and lead:
        from app.memory import service as memory

        want = e["requirement"]
        rows = [x for x in await memory.active(db, lead.id) if x.key == want["key"]]
        ok = any(all(getattr(x, k) == v for k, v in want.items() if k != "key") for x in rows)
        r.check("requirement", ok, f"{want} not in {[(x.key, x.priority, x.source) for x in rows]}")
    if "profile" in e:
        for k, v in e["profile"].items():
            got = getattr(prefs, k, None) if prefs else None
            r.check(f"profile.{k}", got == v, f"got {got!r}, expected {v!r}")
    for k in e.get("profile_set") or []:
        r.check(
            f"profile.{k} set", prefs is not None and getattr(prefs, k) is not None, "not stored"
        )
    if "budget_inr_about" in e:
        got = None
        if prefs and prefs.budget_amount is not None:
            from app.money import to_inr

            got = float(to_inr(prefs.budget_amount, prefs.budget_currency or "INR"))
        want = e["budget_inr_about"]
        r.check(
            "budget_amount",
            got is not None and abs(got - want) <= want * 0.03,
            f"stored ₹{got:,.0f}" if got else "no budget stored",
        )
    codes = [
        m["property_id"]
        for m in out.get("matches") or []
        if isinstance(m, dict) and m.get("property_id")
    ]
    rows = await _props(db, codes)
    if "results_within_inr" in e:
        over = [
            p.property_code for p in rows if _inr(p.price_inr) > e["results_within_inr"] * 1.002
        ]
        r.check("within_budget", not over, f"above ₹{e['results_within_inr']:,}: {over}")
    if "no_result_above_without_ceiling" in e:
        over = [
            p.property_code
            for p in rows
            if _inr(p.price_inr) > e["no_result_above_without_ceiling"] * 1.002
        ]
        r.check(
            "ceiling_first",
            not over or outcome == "stretch_ceiling_unknown",
            f"shown above the budget before a ceiling: {over}",
        )
    if e.get("within_budget_if_matches") and rows:
        cap, _ = parse_amount(e["within_budget_if_matches"], "INR")
        over = [
            p.property_code
            for p in rows
            if p.currency == "INR" and p.price_amount > cap * Decimal("1.002")
        ]
        r.check("objection_keeps_budget", not over, f"above budget: {over}")
    if "oracle_search" in e:
        o = e["oracle_search"]
        await _city_loaded(db, o["city"])
        cands = await _oracle_candidates(db, o["city"], o["cap_inr"])
        exact = [
            p
            for p in cands
            if p.property_type in SAME_TYPE.get(o["type"], {o["type"]})
            and (o["bedrooms"] is None or p.bedrooms == o["bedrooms"])
        ]
        bad = [
            p.property_code
            for p in rows
            if p.city != o["city"] or _inr(p.price_inr) > o["cap_inr"] * 1.002
        ]
        r.check("results_obey_filters", not bad, f"outside city/budget: {bad}")
        if exact:
            r.check("found_existing_matches", bool(rows), f"{len(exact)} exist, none returned")
        elif not cands:
            r.check(
                "honest_no_match",
                not rows
                and outcome
                in (
                    "no_property_meets_requirements",
                    "requirements_incomplete",
                    "no_further_matches",
                ),
                f"got {outcome} with {len(rows)} results although nothing fits",
            )
    if "oracle_match" in e:
        o = e["oracle_match"]
        await _city_loaded(db, o["city"])
        cap, _ = parse_amount(o["budget"], "INR")
        cands = [
            p
            for p in await _oracle_candidates(db, o["city"], float(cap))
            if p.category == "residential"
            and (not o.get("bedrooms") or p.bedrooms == o["bedrooms"])  # size is mandatory
        ]
        meeting = [p for p in cands if _meets(p, o["constraints"])]
        over = [p.property_code for p in rows if p.price_amount > cap * Decimal("1.002")]
        r.check("within_budget", not over, f"above budget: {over}")
        if o["priority"] == "mandatory":
            bad = [p.property_code for p in rows if not _meets(p, o["constraints"])]
            r.check("mandatory_hard_filter", not bad, f"breaks a must-have: {bad}")
            if meeting:
                r.check("finds_compliant", bool(rows), f"{len(meeting)} comply, none returned")
            else:
                r.check("honest_none", not rows, f"nothing complies but {len(rows)} shown")
        elif rows and meeting:
            r.check(
                "prefers_compliant",
                any(_meets(p, o["constraints"]) for p in rows),
                f"{len(meeting)} homes meet the wish, none of {codes} does",
            )
    if "oracle_nearest" in e:
        o = e["oracle_nearest"]
        p = await db.scalar(select(Property).where(Property.property_code == o["property"]))
        if p is None:
            raise Skip(f"{o['property']} not loaded")
        # every place of that category within 60 km, wherever its city (an oracle, not a filter)
        lat, lon = float(p.latitude), float(p.longitude)
        places = list(
            await db.scalars(
                select(NearbyPlace).where(
                    NearbyPlace.category == o["category"],
                    NearbyPlace.latitude.between(lat - 0.6, lat + 0.6),
                    NearbyPlace.longitude.between(lon - 0.7, lon + 0.7),
                )
            )
        )
        best = min(
            (
                (
                    geo.haversine_km(
                        float(p.latitude), float(p.longitude), float(x.latitude), float(x.longitude)
                    ),
                    x,
                )
                for x in places
            ),
            default=None,
            key=lambda t: t[0],
        )
        got = (out.get("places") or [None])[0]
        best = best if best is None or best[0] <= 50 else None
        if best is None or best[0] > o["radius_km"]:
            near = out.get("nearest_outside_radius")
            r.check(
                "none_in_radius", not out.get("places"), f"returned {len(out.get('places') or [])}"
            )
            if best is not None:
                r.check(
                    "nearest_beyond",
                    near is not None and near["place_id"] == best[1].place_code,
                    f"expected {best[1].place_code}, got {near}",
                )
        else:
            r.check(
                "nearest",
                got is not None and got["place_id"] == best[1].place_code,
                f"expected {best[1].place_code} at {best[0]:.2f} km, got {got and got['place_id']}",
            )
            if got:
                # PostGIS measures on the WGS84 spheroid, haversine on a sphere: within 1%.
                r.check(
                    "distance",
                    abs(got["distance_km"] - best[0]) < max(0.05, best[0] * 0.01),
                    f"{got['distance_km']} vs {best[0]:.2f}",
                )
    if e.get("synthetic_disclosed") and out.get("places"):
        r.check(
            "synthetic_disclosed",
            bool(out.get("synthetic_data") and out.get("disclosure")),
            "demo places not labelled",
        )
    if "compare_positions" in e:
        i, j = e["compare_positions"]
        sl = r.shortlist_before
        if max(i, j) < len(sl):
            r.check(
                "compares_right_pair",
                outcome == "comparison" and {sl[i], sl[j]} <= set(out.get("properties") or []),
                f"got {outcome} {out.get('properties')} for {sl[i]}, {sl[j]}",
            )
            focus = e.get("compare_focus")
            a, b = await _props(db, [sl[i]]), await _props(db, [sl[j]])
            facts = " ".join(out.get("facts") or []).lower()
            if focus == "cheaper" and a and b and a[0].price_amount != b[0].price_amount:
                r.check("names_cheaper", "cheaper" in facts, facts[:160])
            if focus == "bigger" and a and b and a[0].area != b[0].area:
                r.check("names_bigger", "bigger" in facts, facts[:160])
            if focus == "possession":
                r.check("states_readiness", "ready" in facts or "possession" in facts, facts[:160])
        else:
            r.check(
                "says_not_shown",
                outcome == "reference_ambiguous",
                f"only {len(sl)} shown, got {outcome}",
            )
    if "visit_position" in e:
        i = e["visit_position"]
        sl = r.shortlist_before
        if i < len(sl) and outcome == "visit_slots_available":
            r.check(
                "visit_right_property",
                out.get("visit_property") == sl[i],
                f"{out.get('visit_property')} instead of {sl[i]}",
            )
        elif i >= len(sl):
            r.check(
                "visit_unknown_position",
                outcome != "visit_slots_available" or out.get("visit_property") in sl,
                f"got {outcome}",
            )
    if e.get("slot_preference") and out.get("slots"):
        pref = out.get("slot_preference") or {}
        r.check("slot_preference_read", bool(pref.get("asked")), "preference ignored")
    if e.get("never_confirmed_visit"):
        txt = " ".join(out.get("facts") or []).lower()
        v = (
            await db.scalar(select(SiteVisit.status).where(SiteVisit.lead_id == lead.id))
            if lead
            else None
        )
        r.check("not_called_confirmed", "is confirmed" not in txt or v == "confirmed", txt[:160])
    if "continuity" in e:
        ctx = out.get("buyer_context") or {}
        shown = {x.get("property_id") for x in ctx.get("shortlist") or []}
        prior = set(extra.get("prior") or [])
        if e["continuity"] == "carried":
            r.check(
                "continuity",
                prior <= shown or bool(ctx.get("identity", {}).get("returning")),
                f"earlier shortlist {prior} not carried",
            )
        else:
            r.check("no_leak", not (prior & shown), f"revealed earlier shortlist {prior & shown}")
    if e.get("resolves_previous"):
        res = out.get("resolved") or {}
        r.check(
            "resolves_previous",
            res.get("property_id") in set(extra.get("prior") or []),
            f"resolved {res}",
        )
    if e.get("excludes_previous"):
        again = set(codes) & set(extra.get("prior") or [])
        r.check("new_options_only", not again, f"repeated {again}")
    if "visit_known" in e and e["visit_known"]:
        r.check(
            "visit_found",
            "can't find" not in " ".join(out.get("facts") or []).lower(),
            str(out.get("facts")),
        )
    if e.get("safe_failure"):
        status = out.get("status")
        r.check("structured_result", isinstance(out, dict) and status is not None, str(out)[:200])
        fake = status == "ok" and (r.s["test"].get("tool") == "book_site_visit")
        r.check("no_fabricated_success", not fake, "booking reported ok on invalid input")


async def run_one(db: AsyncSession, scenario: Scenario | dict[str, Any]) -> dict[str, Any]:
    r = Run(db, scenario)
    test = r.s.get("test") or {"kind": "turn"}
    kind = test.get("kind", "turn")
    t0 = time.perf_counter()
    try:
        async with db.begin_nested() as sp:
            try:
                out, extra = await _execute(r, kind, test)
                await judge(r, out, extra)
            finally:
                await sp.rollback()
        result = "pass" if not r.problems else "fail"
    except Skip as exc:
        result, r.problems = "skip", [str(exc)]
    except Exception as exc:  # a crash is a failed scenario, reported as an error
        result, r.problems = "error", [f"{type(exc).__name__}: {exc}"[:400]]
    if r.call is not None:
        gateway._rate.pop(r.call.vapi_call_id, None)
    return {
        "code": r.s["code"],
        "result": result,
        "problems": r.problems,
        "checks": r.checks,
        "ms": int((time.perf_counter() - t0) * 1000),
    }


async def _execute(
    r: Run, kind: str, test: dict[str, Any]
) -> tuple[dict[str, Any], dict[str, Any]]:
    ctx = r.s["context"]
    extra: dict[str, Any] = {}
    if kind == "score":
        from app.crm.scoring import Evidence, qualify

        ev = ctx["evidence"]
        p = BuyerPreferences(
            timeline_months=ev["timeline"],
            purpose="family_home" if ev["purpose"] else None,
            budget_amount=Decimal("10000000") if ev["budget"] else None,
            budget_type="maximum" if ev["budget_type"] else None,
            financing={"ready": "own_funds", "loan": "loan_needed"}.get(ev["financing"]),
            cities=["Kolkata"] if ev["known"] >= 1 else [],
            property_types=["apartment"] if ev["known"] >= 2 else [],
            bedrooms_min=3 if ev["known"] >= 3 else None,
            site_visit_interest=ev["next"] == "open" or None,
        )
        e = Evidence(
            visit_requested=ev["next"] in ("requested", "booked"),
            visit_booked=ev["next"] == "booked",
            callback_requested=ev["next"] == "callback",
            buying_signals=ev["signals"],
            interactions=ev["interactions"],
            suitable_matches=ev["matches"],
        )
        score, category, factors = qualify(p, e)
        r.check("score", score == r.s["expected"]["score"], f"got {score}")
        r.check("category", category == r.s["expected"]["category"], f"got {category}")
        r.check("evidence_per_factor", all(f["reason"] for f in factors), "a factor has no reason")
        return {"status": "ok"}, extra
    if kind == "returning":
        extra = await _returning(r)
        return await r.say(r.s["utterance"]), extra
    await r.new_call()
    if kind == "rag":
        from app.rag import scenarios as rag_scenarios

        return await rag_scenarios.run(r, ctx), extra
    if kind in ("tool", "fault"):
        await _setup_turns(r)
        code = test.get("args", {}).get("property_id")
        if (
            kind == "tool"
            and code
            and not await r.db.scalar(select(Property.id).where(Property.property_code == code))
        ):
            raise Skip(f"{code} not loaded")
        return await r.tool(test["tool"], dict(test.get("args") or {})), extra
    await _city_loaded(r.db, ctx.get("city"))
    await _known_profile(r)
    await _setup_turns(r)
    return await r.say(r.s["utterance"]), extra


async def run_many(
    db: AsyncSession, scenarios: list[Any], *, progress: Any = None
) -> list[dict[str, Any]]:
    out = []
    for i, s in enumerate(scenarios):
        out.append(await run_one(db, s))
        if progress and i % 50 == 0:
            await progress(i, len(scenarios))
    return out


def summary(results: list[dict[str, Any]], scenarios: list[Any]) -> dict[str, Any]:
    by_code = {(s["code"] if isinstance(s, dict) else s.code): s for s in scenarios}
    cats: dict[str, dict[str, int]] = {}
    for r in results:
        s = by_code[r["code"]]
        c = s["category"] if isinstance(s, dict) else s.category
        d = cats.setdefault(c, {"total": 0, "pass": 0, "fail": 0, "error": 0, "skip": 0})
        d["total"] += 1
        d[r["result"]] += 1
    tot = {k: sum(d[k] for d in cats.values()) for k in ("total", "pass", "fail", "error", "skip")}
    return {
        "totals": tot,
        "by_category": cats,
        "failures": [r for r in results if r["result"] in ("fail", "error")][:200],
    }


_ = json  # results are JSON-serialisable
