"""Dataset statistics and validation against the DATABASE (not the files): what is actually
stored, whether it is unique and complete, how it is distributed, and whether the search path
finds records and returns only what the filters ask for."""

from __future__ import annotations

import random
import time
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import and_, case, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import NearbyPlace, Property, Setting
from app.money import USD_RATES
from app.properties import engine

LAKH, CRORE = 100_000, 10_000_000
BANDS = [
    ("₹20–30 lakh", 20 * LAKH, 30 * LAKH, 200),
    ("₹30–50 lakh", 30 * LAKH, 50 * LAKH, 250),
    ("₹50 lakh–1 crore", 50 * LAKH, CRORE, 300),
    ("₹1–2 crore", CRORE, 2 * CRORE, 300),
    ("₹2–5 crore", 2 * CRORE, 5 * CRORE, 300),
    ("₹5–10 crore", 5 * CRORE, 10 * CRORE, 250),
    ("₹10–20 crore", 10 * CRORE, 20 * CRORE, 250),
    ("₹20–50 crore", 20 * CRORE, 50 * CRORE, 250),
    ("₹50–100 crore", 50 * CRORE, 100 * CRORE, 200),
    ("₹100 crore and above", 100 * CRORE, None, 200),
]
MIN_RECORDS = 2500
# Fields every record must have (mandatory list in the specification, section 3.4).
REQUIRED = {
    "name": Property.name,
    "country": Property.country,
    "state": Property.state,
    "city": Property.city,
    "locality": Property.locality,
    "address": Property.address,
    "latitude": Property.latitude,
    "longitude": Property.longitude,
    "property_type": Property.property_type,
    "subtype": Property.subtype,
    "price_min": Property.price_min,
    "price_max": Property.price_max,
    "price_inr": Property.price_inr,
    "area": Property.area,
    "construction_status": Property.construction_status,
    "developer": Property.developer_id,
    "project": Property.project_id,
    "legal_status": Property.legal_status,
    "availability": Property.availability,
    "investment_suitability": Property.investment_suitability,
    "rental_potential": Property.rental_potential,
    "data_updated_at": Property.data_updated_at,
}


def _band_case() -> Any:
    whens = []
    for name, lo, hi, _ in BANDS:
        cond = (
            Property.price_inr >= lo
            if hi is None
            else and_(Property.price_inr >= lo, Property.price_inr < hi)
        )
        whens.append((cond, name))
    return case(*whens, else_="below ₹20 lakh")


async def stats(db: AsyncSession) -> dict[str, Any]:
    total = await db.scalar(select(func.count()).select_from(Property)) or 0

    async def group(col: Any, where: Any = None) -> dict[str, int]:
        stmt = select(col, func.count()).group_by(col).order_by(func.count().desc())
        if where is not None:
            stmt = stmt.where(where)
        return {str(k): v for k, v in (await db.execute(stmt)).all()}

    sale = Property.price_period == "total"
    band_counts = await group(_band_case(), sale)
    bands = [
        {
            "band": n,
            "records": band_counts.get(n, 0),
            "target": t,
            "met": band_counts.get(n, 0) >= t,
        }
        for n, _, _, t in BANDS
    ]
    incomplete_by_field = {}
    for name, col in REQUIRED.items():
        n = await db.scalar(select(func.count()).select_from(Property).where(col.is_(None)))
        if n:
            incomplete_by_field[name] = n
    any_missing = or_(*[c.is_(None) for c in REQUIRED.values()])
    incomplete = await db.scalar(select(func.count()).select_from(Property).where(any_missing))
    sig = (
        select(
            Property.city,
            Property.project_id,
            Property.property_type,
            Property.bedrooms,
            Property.area,
            Property.price_amount,
            func.count().label("n"),
        )
        .group_by(
            Property.city,
            Property.project_id,
            Property.property_type,
            Property.bedrooms,
            Property.area,
            Property.price_amount,
        )
        .having(func.count() > 1)
        .subquery()
    )
    duplicates = await db.scalar(select(func.coalesce(func.sum(sig.c.n - 1), 0))) or 0
    dup_desc = (
        select(Property.description, func.count().label("n"))
        .where(Property.description != "")
        .group_by(Property.description)
        .having(func.count() > 1)
        .subquery()
    )
    duplicate_descriptions = (
        await db.scalar(select(func.coalesce(func.sum(dup_desc.c.n - 1), 0))) or 0
    )
    bad_coords = (
        await db.scalar(
            select(func.count())
            .select_from(Property)
            .where(
                or_(
                    Property.latitude.is_(None),
                    Property.longitude.is_(None),
                    Property.latitude < -90,
                    Property.latitude > 90,
                    Property.longitude < -180,
                    Property.longitude > 180,
                )
            )
        )
        or 0
    )
    bad_currency = (
        await db.scalar(
            select(func.count())
            .select_from(Property)
            .where(Property.currency.not_in(list(USD_RATES)))
        )
        or 0
    )
    demo = (
        await db.scalar(
            select(func.count()).select_from(Property).where(Property.data_source == "demo")
        )
        or 0
    )
    demo_unlabelled = (
        await db.scalar(
            select(func.count())
            .select_from(Property)
            .where(
                Property.data_source == "demo",
                or_(Property.demo_status.is_(None), Property.demo_status == ""),
            )
        )
        or 0
    )
    places = await db.scalar(select(func.count()).select_from(NearbyPlace)) or 0
    return {
        "total": total,
        "sale": await db.scalar(select(func.count()).select_from(Property).where(sale)) or 0,
        "rent": await db.scalar(select(func.count()).select_from(Property).where(~sale)) or 0,
        "unique_codes": await db.scalar(select(func.count(func.distinct(Property.property_code)))),
        "by_budget_band": bands,
        "by_country": await group(Property.country),
        "by_city": await group(Property.city),
        "by_property_type": await group(Property.property_type),
        "by_availability": await group(Property.availability),
        "by_construction_status": await group(Property.construction_status),
        "by_data_source": await group(Property.data_source),
        "incomplete_records": incomplete or 0,
        "incomplete_by_field": incomplete_by_field,
        "duplicate_records": int(duplicates),
        "duplicate_descriptions": int(duplicate_descriptions),
        "invalid_coordinates": bad_coords,
        "invalid_currency": bad_currency,
        "demo_records": demo,
        "demo_records_unlabelled": demo_unlabelled,
        "nearby_places": places,
        "nearby_places_by_category": await _place_groups(db),
    }


async def _place_groups(db: AsyncSession) -> dict[str, int]:
    rows = (
        await db.execute(
            select(NearbyPlace.category, func.count())
            .group_by(NearbyPlace.category)
            .order_by(func.count().desc())
        )
    ).all()
    return {k: v for k, v in rows}


def _matches(p: Property, c: engine.Criteria) -> list[str]:
    """Why a returned row breaks the filters it was searched with (empty when it doesn't)."""
    bad = []
    if c.cities and not any(x.lower() in p.city.lower() for x in c.cities):
        bad.append("city")
    if c.property_types and p.property_type not in c.property_types:
        bad.append("type")
    if c.bedrooms_min is not None and (p.bedrooms is None or p.bedrooms < c.bedrooms_min):
        bad.append("bedrooms")
    if c.listing_type and p.listing_type != c.listing_type:
        bad.append("listing")
    if c.price_max is not None:
        cur = (c.currency or "USD").upper()
        price = p.price_amount if p.currency == cur else Decimal(p.price_usd) * USD_RATES[cur]
        if price > c.price_max * Decimal("1.002"):
            bad.append("price")
    return bad


async def search_checks(db: AsyncSession, samples: int = 120, seed: int = 7) -> dict[str, Any]:
    """Searchability: each sampled record must be found by a search built from its own city,
    type, bedrooms and a budget just above its price. Filter accuracy: every record returned
    must satisfy those filters."""
    ids = list(
        await db.scalars(
            select(Property.id)
            .where(Property.price_period == "total")
            .order_by(Property.property_code)
        )
    )
    rng = random.Random(seed)
    picked = rng.sample(ids, min(samples, len(ids)))
    found, violations, returned, t0 = 0, [], 0, time.perf_counter()
    for pid in picked:
        p = await db.get(Property, pid)
        assert p is not None
        c = engine.Criteria(
            cities=[p.city],
            property_types=[p.property_type],
            bedrooms_min=p.bedrooms,
            listing_type="sale",
            price_max=p.price_amount * Decimal("1.01"),
            currency=p.currency,
            sort="price_desc",
        )
        rows, total = await engine.search(db, c, page=1, page_size=200)
        returned += len(rows)
        if any(r.id == p.id for r in rows):
            found += 1
        for r in rows:
            why = _matches(r, c)
            if why:
                violations.append(
                    {"searched_for": p.property_code, "returned": r.property_code, "breaks": why}
                )
    ms = (time.perf_counter() - t0) * 1000
    return {
        "samples": len(picked),
        "found_by_own_filters": found,
        "results_checked": returned,
        "filter_violations": len(violations),
        "violation_examples": violations[:10],
        "avg_search_ms": round(ms / max(1, len(picked)), 1),
    }


async def validate(db: AsyncSession, *, actor: str = "system") -> dict[str, Any]:
    s = await stats(db)
    q = await search_checks(db)
    checks = [
        ("At least 2,500 records stored", s["total"] >= MIN_RECORDS, f"{s['total']:,} stored"),
        (
            "Property codes unique",
            s["unique_codes"] == s["total"],
            f"{s['unique_codes']:,} unique of {s['total']:,}",
        ),
        (
            "No duplicate records",
            s["duplicate_records"] == 0,
            f"{s['duplicate_records']} duplicates",
        ),
        (
            "No duplicate descriptions",
            s["duplicate_descriptions"] == 0,
            f"{s['duplicate_descriptions']} duplicates",
        ),
        (
            "Coordinates valid",
            s["invalid_coordinates"] == 0,
            f"{s['invalid_coordinates']} invalid or missing",
        ),
        ("Currencies known", s["invalid_currency"] == 0, f"{s['invalid_currency']} unknown"),
        (
            "Mandatory fields complete",
            s["incomplete_records"] == 0,
            f"{s['incomplete_records']} incomplete",
        ),
        (
            "Every budget band at target",
            all(b["met"] for b in s["by_budget_band"]),
            f"{sum(b['met'] for b in s['by_budget_band'])} of {len(s['by_budget_band'])} bands",
        ),
        (
            "Demo records labelled synthetic",
            s["demo_records_unlabelled"] == 0,
            f"{s['demo_records_unlabelled']} unlabelled",
        ),
        (
            "Searchable",
            q["found_by_own_filters"] == q["samples"],
            f"{q['found_by_own_filters']} of {q['samples']} found by their own filters",
        ),
        (
            "Filters accurate",
            q["filter_violations"] == 0,
            f"{q['filter_violations']} wrong results in {q['results_checked']:,} checked",
        ),
        ("Nearby places loaded", s["nearby_places"] > 0, f"{s['nearby_places']:,} places"),
    ]
    result = {
        "ok": all(ok for _, ok, _ in checks),
        "checked_at": datetime.now(UTC).isoformat(),
        "checked_by": actor,
        "checks": [{"check": n, "ok": ok, "detail": d} for n, ok, d in checks],
        "stats": s,
        "search": q,
    }
    row = await db.get(Setting, "dataset_validation")
    summary = {k: result[k] for k in ("ok", "checked_at", "checked_by", "checks")}
    if row is None:
        db.add(Setting(key="dataset_validation", value=summary))
    else:
        row.value = summary
    await db.flush()
    return result


async def last_validation(db: AsyncSession) -> dict[str, Any] | None:
    row = await db.get(Setting, "dataset_validation")
    return row.value if row else None
