"""Geospatial intelligence: nearby places, distances and locality centres.

Uses PostGIS (geography columns and GiST indexes from migration 0005) when the database has it,
and an equivalent haversine query over a latitude/longitude bounding box when it does not, so
results are the same either way. The demo places are SYNTHETIC: every result carries
`synthetic: true` and a note, and callers must say so when they mention a place."""

from __future__ import annotations

import json
import math
import re
import uuid
from decimal import Decimal
from pathlib import Path
from typing import Any

from sqlalchemy import delete, func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import NearbyPlace, Property

SYNTHETIC_NOTE = "Synthetic demo place: invented name and position, not a verified facility."
CATEGORY_LABELS = {
    "hospital": "Hospital",
    "clinic": "Clinic",
    "pharmacy": "Pharmacy",
    "school": "School",
    "college": "College",
    "university": "University",
    "shopping_mall": "Shopping mall",
    "market": "Market",
    "supermarket": "Supermarket",
    "railway_station": "Railway station",
    "metro_station": "Metro station",
    "bus_stop": "Bus stop",
    "airport": "Airport",
    "park": "Park",
    "restaurant": "Restaurant",
    "bank": "Bank",
    "atm": "ATM",
    "office": "Office park",
    "business_district": "Business district",
}
# Words buyers use -> categories. Order matters: longer phrases first.
CATEGORY_WORDS: list[tuple[str, list[str]]] = [
    ("office park", ["office"]),
    ("metro station", ["metro_station"]),
    ("railway station", ["railway_station"]),
    ("train station", ["railway_station", "metro_station"]),
    ("bus stop", ["bus_stop"]),
    ("shopping mall", ["shopping_mall"]),
    ("business district", ["business_district"]),
    ("public transport", ["metro_station", "railway_station", "bus_stop"]),
    ("transport", ["metro_station", "railway_station", "bus_stop"]),
    ("hospital", ["hospital"]),
    ("medical", ["hospital", "clinic"]),
    ("clinic", ["clinic"]),
    ("doctor", ["clinic", "hospital"]),
    ("pharmacy", ["pharmacy"]),
    ("chemist", ["pharmacy"]),
    ("medicine", ["pharmacy"]),
    ("school", ["school"]),
    ("college", ["college"]),
    ("university", ["university"]),
    ("mall", ["shopping_mall"]),
    ("supermarket", ["supermarket"]),
    ("grocery", ["supermarket", "market"]),
    ("market", ["market"]),
    ("metro", ["metro_station"]),
    ("subway", ["metro_station"]),
    ("mrt", ["metro_station"]),
    ("underground", ["metro_station"]),
    ("station", ["metro_station", "railway_station"]),
    ("train", ["railway_station", "metro_station"]),
    ("bus", ["bus_stop"]),
    ("airport", ["airport"]),
    ("park", ["park"]),
    ("garden", ["park"]),
    ("restaurant", ["restaurant"]),
    ("cafe", ["restaurant"]),
    ("food", ["restaurant"]),
    ("bank", ["bank"]),
    ("atm", ["atm"]),
    ("cash", ["atm"]),
    ("office", ["office"]),  # the category's own name: only that category
    ("work", ["office", "business_district"]),
    # Hindi / Bengali romanised
    ("aspatal", ["hospital"]),
    ("haspatal", ["hospital"]),
    ("hasapatal", ["hospital"]),
    ("vidyalaya", ["school"]),
    ("skool", ["school"]),
]
EARTH_KM = 6371.0088

_postgis: bool | None = None


def reset_cache() -> None:
    global _postgis
    _postgis = None


async def has_postgis(db: AsyncSession) -> bool:
    """True when the geography columns exist (PostGIS installed and migration applied)."""
    global _postgis
    if _postgis is None:
        n = await db.scalar(
            text(
                "SELECT count(*) FROM information_schema.columns "
                "WHERE table_name = 'nearby_places' AND column_name = 'geog'"
            )
        )
        _postgis = bool(n)
    return _postgis


def categories_for(words: str) -> list[str]:
    """Categories named in free text ('a hospital or clinic nearby')."""
    w = f" {words.lower()} "
    out: list[str] = []
    for phrase, cats in CATEGORY_WORDS:
        if f" {phrase}" in w or w.strip() == phrase:
            for c in cats:
                if c not in out:
                    out.append(c)
            w = w.replace(phrase, " ")
    for c in CATEGORY_LABELS:  # category keys left in the text, as whole words
        if re.search(rf"\b{re.escape(c)}\b", w) and c not in out:
            out.append(c)
    return out


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    h = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * EARTH_KM * math.asin(min(1.0, math.sqrt(h)))


def _row(r: Any, dist_km: float) -> dict[str, Any]:
    return {
        "place_id": r.place_code,
        "name": r.name,
        "category": r.category,
        "category_label": CATEGORY_LABELS.get(r.category, r.category),
        "address": r.address,
        "locality": r.locality,
        "city": r.city,
        "latitude": float(r.latitude),
        "longitude": float(r.longitude),
        "distance_km": round(dist_km, 2),
        "synthetic": r.data_source == "demo",
        "note": SYNTHETIC_NOTE if r.data_source == "demo" else None,
    }


async def nearby(
    db: AsyncSession,
    lat: float,
    lon: float,
    *,
    categories: list[str] | None = None,
    radius_km: float = 3.0,
    limit: int = 5,
    per_category: int | None = None,
) -> list[dict[str, Any]]:
    """Places within radius_km of a point, nearest first. With per_category, at most that many
    of each category (the nearest ones)."""
    radius_km = max(0.05, min(float(radius_km), 50.0))
    limit = max(1, min(int(limit), 100))
    cats = [c for c in (categories or []) if c in CATEGORY_LABELS]
    params: dict[str, Any] = {
        "lat": lat,
        "lon": lon,
        "r": radius_km * 1000,
        "lim": limit * 6,
        "anycat": not cats,
        "cats": cats or [""],
    }
    if await has_postgis(db):
        sql = (
            "SELECT place_code, name, category, address, locality, city, latitude, longitude, "
            "data_source, ST_Distance(geog, ST_SetSRID(ST_MakePoint(:lon, :lat), 4326)::geography)"
            " / 1000.0 AS km FROM nearby_places "
            "WHERE ST_DWithin(geog, ST_SetSRID(ST_MakePoint(:lon, :lat), 4326)::geography, :r)"
            " AND (:anycat OR category = ANY(:cats))"
            " ORDER BY geog <-> ST_SetSRID(ST_MakePoint(:lon, :lat), 4326)::geography LIMIT :lim"
        )
    else:
        dlat = radius_km / 111.0
        dlon = radius_km / (111.0 * max(0.05, math.cos(math.radians(lat))))
        params |= {
            "la0": lat - dlat,
            "la1": lat + dlat,
            "lo0": lon - dlon,
            "lo1": lon + dlon,
            "R": EARTH_KM,
        }
        sql = (
            "SELECT * FROM (SELECT place_code, name, category, address, locality, city, latitude, "
            "longitude, data_source, (2 * :R * asin(least(1, sqrt(power(sin(radians(latitude - "
            ":lat) / 2), 2) + cos(radians(:lat)) * cos(radians(latitude)) * "
            "power(sin(radians(longitude - :lon) / 2), 2))))) AS km FROM nearby_places "
            "WHERE latitude BETWEEN :la0 AND :la1 AND longitude BETWEEN :lo0 AND :lo1"
            " AND (:anycat OR category = ANY(:cats))) x WHERE km <= :r / 1000.0 ORDER BY km "
            "LIMIT :lim"
        )
    rows = (await db.execute(text(sql), params)).all()
    out: list[dict[str, Any]] = []
    seen: dict[str, int] = {}
    for r in rows:
        if per_category is not None:
            if seen.get(r.category, 0) >= per_category:
                continue
            seen[r.category] = seen.get(r.category, 0) + 1
        out.append(_row(r, float(r.km)))
        if len(out) >= limit:
            break
    return out


async def nearest(
    db: AsyncSession, lat: float, lon: float, category: str, *, within_km: float = 25.0
) -> dict[str, Any] | None:
    found = await nearby(db, lat, lon, categories=[category], radius_km=within_km, limit=1)
    return found[0] if found else None


async def nearest_per_category(
    db: AsyncSession, lat: float, lon: float, *, within_km: float = 30.0
) -> list[dict[str, Any]]:
    out = []
    for c in CATEGORY_LABELS:
        n = await nearest(db, lat, lon, c, within_km=within_km)
        if n:
            out.append(n)
    return out


def coords(p: Property) -> tuple[float, float] | None:
    if p.latitude is None or p.longitude is None:
        return None
    return float(p.latitude), float(p.longitude)


async def property_nearby(
    db: AsyncSession,
    p: Property,
    *,
    categories: list[str] | None = None,
    radius_km: float = 3.0,
    limit: int = 5,
) -> dict[str, Any]:
    c = coords(p)
    if c is None:
        return {
            "ok": False,
            "property_id": p.property_code,
            "error": "This property has no map position, so distances can't be measured.",
        }
    places = await nearby(
        db,
        *c,
        categories=categories,
        radius_km=radius_km,
        limit=limit,
        per_category=None if categories and len(categories) == 1 else 2,
    )
    nearest_any = None
    if categories and not places:
        # nothing inside the radius: say how far the nearest one is instead
        nearest_any = await nearby(db, *c, categories=categories, radius_km=50, limit=1)
    synthetic = any(x["synthetic"] for x in places + (nearest_any or []))
    return {
        "ok": True,
        "property_id": p.property_code,
        "property": p.name,
        "position": {
            "latitude": c[0],
            "longitude": c[1],
            "verified": bool(p.location_verified),
            "source": p.location_source,
        },
        "searched": {"categories": categories or "all", "radius_km": radius_km},
        "places": places,
        "nearest_outside_radius": nearest_any[0] if nearest_any else None,
        "synthetic_data": synthetic,
        "disclosure": (
            "These places and the property's position are synthetic demo data; say so, and "
            "don't present them as real facilities."
        )
        if synthetic or p.data_source == "demo"
        else None,
        "method": "PostGIS geography distance" if await has_postgis(db) else "haversine distance",
    }


async def distance_between(db: AsyncSession, a: Property, b: Property) -> dict[str, Any]:
    ca, cb = coords(a), coords(b)
    if ca is None or cb is None:
        return {"ok": False, "error": "One of the properties has no map position."}
    km = haversine_km(*ca, *cb)
    na = {x["category"]: x for x in (a.nearby_facilities or []) if isinstance(x, dict)}
    nb = {x["category"]: x for x in (b.nearby_facilities or []) if isinstance(x, dict)}
    closer = []
    for cat in sorted(set(na) & set(nb)):
        da, dbb = na[cat].get("distance_km"), nb[cat].get("distance_km")
        if da is None or dbb is None:
            continue
        closer.append(
            {
                "category": cat,
                "label": CATEGORY_LABELS.get(cat, cat),
                a.property_code: da,
                b.property_code: dbb,
                "closer": a.property_code
                if da < dbb
                else (b.property_code if dbb < da else "same"),
            }
        )
    return {
        "ok": True,
        "from": a.property_code,
        "to": b.property_code,
        "straight_line_km": round(km, 2),
        "facility_comparison": closer,
        "synthetic_data": a.data_source == "demo" or b.data_source == "demo",
    }


async def locality_centre(
    db: AsyncSession, place: str, city: str | None = None
) -> dict[str, Any] | None:
    """A rough centre for a locality or landmark the buyer named ('my office is in New Town'):
    the mean position of the properties listed there, else of the places there."""
    q = place.strip()
    if not q:
        return None
    conds = [func.lower(Property.locality) == q.lower()]
    stmt = select(
        func.avg(Property.latitude),
        func.avg(Property.longitude),
        func.count(),
        func.min(Property.city),
        func.min(Property.locality),
    ).where(*conds, Property.latitude.is_not(None))
    if city:
        stmt = stmt.where(func.lower(Property.city) == city.lower())
    lat, lon, n, c, loc = (await db.execute(stmt)).one()
    if not n:
        stmt = select(
            func.avg(Property.latitude),
            func.avg(Property.longitude),
            func.count(),
            func.min(Property.city),
            func.min(Property.locality),
        ).where(Property.locality.ilike(f"%{q}%"), Property.latitude.is_not(None))
        lat, lon, n, c, loc = (await db.execute(stmt)).one()
    if not n:
        stmt = select(
            func.avg(NearbyPlace.latitude),
            func.avg(NearbyPlace.longitude),
            func.count(),
            func.min(NearbyPlace.city),
            func.min(NearbyPlace.locality),
        ).where(NearbyPlace.locality.ilike(f"%{q}%"))
        lat, lon, n, c, loc = (await db.execute(stmt)).one()
    if not n:
        return None
    return {
        "name": loc,
        "city": c,
        "latitude": float(lat),
        "longitude": float(lon),
        "based_on": int(n),
        "approximate": True,
    }


# ----------------------------------------------------------------------------- loading


async def import_places(db: AsyncSession, path: Path, data_source: str = "demo") -> int:
    import asyncio

    if not await asyncio.to_thread(path.exists):
        return 0
    data = json.loads(await asyncio.to_thread(path.read_text, encoding="utf-8"))
    await db.execute(delete(NearbyPlace).where(NearbyPlace.data_source == data_source))
    rows = [
        {
            "id": uuid.uuid4(),
            "place_code": p["place_id"],
            "name": p["name"][:200],
            "category": p["category"],
            "address": (p.get("address") or "")[:300],
            "locality": p.get("locality"),
            "city": p["city"],
            "country": p["country"],
            "latitude": Decimal(str(p["latitude"])),
            "longitude": Decimal(str(p["longitude"])),
            "data_source": data_source,
            "demo_status": (p.get("demo_status") or "")[:120],
        }
        for p in data["places"]
    ]
    for i in range(0, len(rows), 1000):
        await db.execute(NearbyPlace.__table__.insert(), rows[i : i + 1000])
    await db.flush()
    return len(rows)


async def refresh_facilities(db: AsyncSession, *, only_missing: bool = True) -> int:
    """Recompute each property's nearest place per category from the places table (used for
    client imports, which don't carry distances). Returns how many properties changed."""
    stmt = select(Property).where(Property.latitude.is_not(None))
    if only_missing:
        stmt = stmt.where(func.jsonb_array_length(Property.nearby_facilities) == 0)
    n = 0
    for p in (await db.scalars(stmt)).unique():
        found = await nearest_per_category(db, float(p.latitude), float(p.longitude))
        p.nearby_facilities = [
            {
                "category": f["category"],
                "category_label": f["category_label"],
                "name": f["name"],
                "place_id": f["place_id"],
                "distance_km": round(f["distance_km"], 1),
                "synthetic": f["synthetic"],
            }
            for f in found
        ]
        n += 1
    await db.flush()
    return n
