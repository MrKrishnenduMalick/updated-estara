"""Validate the demo dataset and write dataset_report.md + validation_report.json.

    python dataset/validate.py [folder]     # default: dataset/ESTARA_DEMO_DATA

Exit code 1 when anything is invalid or duplicated, there are fewer than 2,500 records, a budget
band is below its target, or a nearby place is invalid. Counts in the report come from the
files themselves, not from the generator. Database-level checks (stored, searchable, filters
correct) run in the backend: GET /api/admin/dataset/validation."""

from __future__ import annotations

import csv
import json
import sys
from collections import Counter
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from expand import BANDS, CATEGORIES, CITY_LEVEL, NEW_ANCHORS, PLACE_NOTE, band_of, haversine_km  # noqa: E402
from generate import CITY_ANCHORS, USD_RATES  # noqa: E402

ANCHORS = {**CITY_ANCHORS, **NEW_ANCHORS}
PLACE_CATEGORIES = set(CATEGORIES) | set(CITY_LEVEL)
MIN_RECORDS = 2500

FOLDER = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).parent / "ESTARA_DEMO_DATA"
DEMO_STATUS = "FICTIONAL DEMO PROPERTY — NOT A REAL LISTING"
CURRENCIES = {"INR", "USD", "AED", "GBP", "EUR", "CAD", "SGD", "AUD"}
TYPES = {"apartment", "flat", "luxury_apartment", "penthouse", "villa", "independent_house",
         "duplex", "studio", "townhouse", "plot", "office", "retail", "investment_unit",
         "mixed_use", "luxury_villa", "farmhouse", "premium_estate", "commercial_building"}
CATEGORIES = {"residential", "commercial", "land", "investment", "mixed_use"}
REQUIRED = ["property_id", "property_name", "project_name", "developer", "country", "city",
            "locality", "address", "property_type", "property_category", "listing_type", "price",
            "currency", "price_period", "area", "area_unit", "construction_status",
            "availability_status", "amenities", "connectivity", "description", "demo_status",
            "state", "subtype", "latitude", "longitude", "price_min", "price_max", "price_inr",
            "legal_status", "rental_potential", "investment_suitability", "image_references",
            "data_source_type", "data_updated_at", "nearby_facilities", "neighbourhood_character"]
ALL_FIELDS = REQUIRED + ["price_usd_approx", "bedrooms", "bathrooms", "carpet_area",
                         "built_up_area", "furnishing", "floor", "total_floors", "parking",
                         "possession_date", "nearby_landmarks", "lifestyle", "investment",
                         "buyer_profile", "main_features", "unique_selling_points",
                         "advantages", "disadvantages", "sales_talking_points", "tags",
                         "maintenance", "has_lift"]
# Plausible price per square foot in INR for a sale listing (land-heavy types per plot sq ft).
# The ceiling (about USD 10,700) is near the highest prices recorded in prime markets.
PPSF_INR = (1_200, 900_000)
AREA_SQFT = {"studio": (250, 700), "plot": (800, 6000), "farmhouse": (15000, 100000),
             "premium_estate": (15000, 130000), "commercial_building": (10000, 320000),
             "luxury_villa": (3500, 26000)}

def check(r: dict) -> list[str]:
    errs = []
    for f in REQUIRED:
        if r.get(f) in (None, "", []):
            errs.append(f"missing {f}")
    if r.get("currency") not in CURRENCIES:
        errs.append(f"unknown currency {r.get('currency')}")
    if r.get("property_type") not in TYPES:
        errs.append(f"unknown property_type {r.get('property_type')}")
    if r.get("property_category") not in CATEGORIES:
        errs.append("unknown property_category")
    if r.get("listing_type") not in ("sale", "rent"):
        errs.append("listing_type must be sale or rent")
    if not isinstance(r.get("price"), (int, float)) or r["price"] <= 0:
        errs.append("price must be a positive number")
    if r.get("listing_type") == "rent" and r.get("price_period") != "month":
        errs.append("rent listings must have price_period month")
    if r.get("area_unit") not in ("sqft", "sqm") or not (r.get("area") or 0) > 0:
        errs.append("area and area_unit invalid")
    beds = r.get("bedrooms")
    if beds is not None and not (0 <= beds <= 10):
        errs.append("bedrooms out of range")
    if r.get("property_type") in ("plot", "office", "retail") and beds:
        errs.append("bedrooms on a non-residential type")
    status = r.get("construction_status")
    if status not in ("ready", "under_construction", "new_launch"):
        errs.append("unknown construction_status")
    pd = r.get("possession_date")
    if status != "ready" and not pd:
        errs.append("possession_date missing for an unfinished project")
    if pd:
        try:
            date.fromisoformat(pd)
        except ValueError:
            errs.append("possession_date is not a date")
    if r.get("availability_status") not in ("available", "limited", "sold_out", "on_hold"):
        errs.append("unknown availability_status")
    if r.get("demo_status") != DEMO_STATUS:
        errs.append("not marked as a fictional demo property")
    lat, lon = r.get("latitude"), r.get("longitude")
    if not isinstance(lat, (int, float)) or not isinstance(lon, (int, float)) \
            or not (-90 <= lat <= 90 and -180 <= lon <= 180):
        errs.append("invalid coordinates")
    elif r.get("city") in ANCHORS and haversine_km((lat, lon), ANCHORS[r["city"]]) > 40:
        errs.append("coordinates more than 40 km from the city")
    price, cur = r.get("price"), r.get("currency")
    if isinstance(price, (int, float)) and cur in USD_RATES:
        inr = price / USD_RATES[cur] * 84.0
        if abs((r.get("price_inr") or 0) - inr) > max(2, inr * 0.001):
            errs.append("price_inr does not match the price and the demo rate")
        if not (r.get("price_min") or 0) <= price <= (r.get("price_max") or 0):
            errs.append("price outside price_min..price_max")
        area = r.get("area") or 0
        sqft = area * 10.7639 if r.get("area_unit") == "sqm" else area
        if r.get("price_period") == "total" and sqft:
            ppsf = inr / sqft
            if not PPSF_INR[0] <= ppsf <= PPSF_INR[1]:
                errs.append(f"implausible price per sq ft (₹{ppsf:,.0f})")
        lo_hi = AREA_SQFT.get(r.get("property_type") or "")
        if lo_hi and sqft and not lo_hi[0] <= sqft <= lo_hi[1]:
            errs.append(f"area {sqft:,.0f} sq ft outside the range for its type")
        if beds and r.get("property_type") not in ("farmhouse", "premium_estate") \
                and sqft and sqft / beds < 200:
            errs.append("too many bedrooms for the area")
    if not r.get("nearby_facilities"):
        errs.append("no nearby facilities")
    elif any(not f.get("synthetic") for f in r["nearby_facilities"]):
        errs.append("nearby facility not marked synthetic")
    for f in ("amenities", "connectivity", "nearby_landmarks", "tags"):
        if f in r and not isinstance(r[f], list):
            errs.append(f"{f} must be a list")
    return errs


def check_places(places: list[dict]) -> tuple[list[str], dict]:
    errs = []
    ids = Counter(p.get("place_id") for p in places)
    errs += [f"duplicate place id {i}" for i, n in ids.items() if n > 1]
    for p in places:
        pid = p.get("place_id")
        if p.get("category") not in PLACE_CATEGORIES:
            errs.append(f"{pid}: unknown category {p.get('category')}")
        if p.get("demo_status") != PLACE_NOTE or p.get("data_source_type") != "synthetic_demo":
            errs.append(f"{pid}: not marked synthetic")
        lat, lon = p.get("latitude"), p.get("longitude")
        if not isinstance(lat, (int, float)) or not -90 <= lat <= 90 or not -180 <= lon <= 180:
            errs.append(f"{pid}: invalid coordinates")
        elif p.get("city") in ANCHORS and haversine_km((lat, lon), ANCHORS[p["city"]]) > 45:
            errs.append(f"{pid}: more than 45 km from its city")
        for f in ("name", "address", "city", "country"):
            if not p.get(f):
                errs.append(f"{pid}: missing {f}")
    stats = {"total": len(places),
             "by_category": dict(Counter(p["category"] for p in places).most_common()),
             "cities": len({p["city"] for p in places})}
    return errs, stats


def check_distances(records: list[dict], places: list[dict], sample: int = 200) -> list[str]:
    """Recompute the nearest place for a sample of records: the stored distances must match."""
    by_id = {p["place_id"]: p for p in places}
    by_city: dict[str, list[dict]] = {}
    for p in places:
        by_city.setdefault(p["city"], []).append(p)
    errs = []
    for r in records[:: max(1, len(records) // sample)]:
        me = (r["latitude"], r["longitude"])
        for f in r.get("nearby_facilities") or []:
            p = by_id.get(f["place_id"])
            if p is None:
                errs.append(f"{r['property_id']}: unknown place {f['place_id']}")
                continue
            d = haversine_km(me, (p["latitude"], p["longitude"]))
            if abs(d - f["distance_km"]) > 0.06:
                errs.append(f"{r['property_id']}: {f['category']} distance {f['distance_km']} != {d:.2f}")
            closer = min(haversine_km(me, (q["latitude"], q["longitude"]))
                         for q in by_city[r["city"]] if q["category"] == f["category"])
            if closer < d - 0.06:
                errs.append(f"{r['property_id']}: a nearer {f['category']} exists")
    return errs


def main() -> int:
    records, files, parse_errors = [], {}, []
    for path in sorted(FOLDER.glob("properties_*/*.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            items = data["properties"]
            if data.get("count") != len(items):
                parse_errors.append(f"{path.name}: count field {data.get('count')} != {len(items)}")
        except (ValueError, KeyError) as exc:
            parse_errors.append(f"{path.name}: {exc}")
            continue
        files[str(path.relative_to(FOLDER))] = len(items)
        records += items
    places_path = FOLDER / "nearby_places" / "nearby_places.json"
    places = json.loads(places_path.read_text(encoding="utf-8"))["places"] if places_path.exists() else []
    place_errs, place_stats = check_places(places)
    distance_errs = check_distances(records, places) if places else ["no nearby places file"]
    csv_counts = {}
    for path in sorted((FOLDER / "csv").glob("properties_*.csv")):
        with path.open(encoding="utf-8") as fh:
            csv_counts[path.name] = sum(1 for _ in csv.DictReader(fh))
    json_by_market = {Path(k).stem: v for k, v in files.items()}
    csv_mismatch = [k for k, v in csv_counts.items() if json_by_market.get(Path(k).stem) != v]

    invalid = {}
    for r in records:
        errs = check(r)
        if errs:
            invalid[r.get("property_id", "?")] = errs
    ids = Counter(r.get("property_id") for r in records)
    dup_ids = [i for i, n in ids.items() if n > 1]
    signature = Counter((r.get("city"), r.get("locality"), r.get("project_name"),
                         r.get("property_type"), r.get("bedrooms"), r.get("area"), r.get("price"))
                        for r in records)
    dup_records = sum(n - 1 for n in signature.values() if n > 1)
    descriptions = Counter(r.get("description") for r in records)
    dup_desc = sum(n - 1 for n in descriptions.values() if n > 1)
    names = Counter(r.get("property_name") for r in records)
    dup_names = sum(n - 1 for n in names.values() if n > 1)
    missing = Counter(f for r in records for f in ALL_FIELDS if f not in r)

    def band(r: dict) -> str:
        if r.get("price_period") == "month":
            return "rentals (monthly)"
        b = band_of(r.get("price_inr") or 0)
        return BANDS[b][0] if b is not None else "below ₹20 lakh"

    by_band = Counter(band(r) for r in records)
    band_rows = {name: {"records": by_band.get(name, 0), "target": t,
                        "met": by_band.get(name, 0) >= t} for name, _, _, t in BANDS}
    sale = sum(1 for r in records if r.get("price_period") == "total")

    stats = {
        "total_records": len(records),
        "files": files, "csv_files": csv_counts, "csv_count_mismatches": csv_mismatch,
        "parse_errors": parse_errors,
        "by_country": dict(Counter(r["country"] for r in records).most_common()),
        "by_city": dict(Counter(r["city"] for r in records).most_common()),
        "by_property_type": dict(Counter(r["property_type"] for r in records).most_common()),
        "by_listing_type": dict(Counter(r["listing_type"] for r in records).most_common()),
        "by_currency": dict(Counter(r["currency"] for r in records).most_common()),
        "by_construction_status": dict(Counter(r["construction_status"] for r in records)
                                       .most_common()),
        "by_availability": dict(Counter(r["availability_status"] for r in records).most_common()),
        "sale_records": sale,
        "by_budget_band_inr": band_rows,
        "rentals": by_band.get("rentals (monthly)", 0),
        "nearby_places": place_stats, "nearby_place_errors": place_errs[:20],
        "nearby_distance_errors": distance_errs[:20],
        "by_state": dict(Counter(r.get("state") for r in records).most_common()),
        "duplicate_ids": dup_ids, "duplicate_records": dup_records,
        "duplicate_descriptions": dup_desc, "duplicate_names": dup_names,
        "invalid_records": len(invalid), "invalid_examples": dict(list(invalid.items())[:20]),
        "missing_fields": dict(missing),
        "all_marked_fictional": all(r.get("demo_status") == DEMO_STATUS for r in records),
    }
    ok = (len(records) >= MIN_RECORDS and not invalid and not dup_ids and dup_records == 0
          and all(v["met"] for v in band_rows.values()) and not place_errs and not distance_errs
          and dup_desc == 0 and not parse_errors and not csv_mismatch
          and stats["all_marked_fictional"])
    stats["result"] = "PASS" if ok else "FAIL"
    (FOLDER / "validation_report.json").write_text(json.dumps(stats, indent=1, ensure_ascii=False)
                                                  + "\n", encoding="utf-8")

    def table(title: str, d: dict) -> str:
        rows = "\n".join(f"| {k} | {v} |" for k, v in d.items())
        return f"### {title}\n\n| Value | Records |\n| --- | --- |\n{rows}\n"

    md = [f"# ESTARA demo dataset: validation report\n",
          f"**Result: {stats['result']}**. {len(records)} records, every one marked "
          f"\"{DEMO_STATUS}\".\n",
          "| Check | Result |\n| --- | --- |",
          f"| Total records (≥ {MIN_RECORDS:,}) | {len(records)} ({sale} for sale, "
          f"{by_band.get('rentals (monthly)', 0)} rentals) |",
          f"| Budget bands at or above target | {sum(v['met'] for v in band_rows.values())} of {len(band_rows)} |",
          f"| Synthetic nearby places | {len(places)} ({len(place_errs)} invalid) |",
          f"| Stored distances re-checked against the places | {len(distance_errs)} mismatches |",
          f"| Invalid records | {len(invalid)} |",
          f"| Duplicate ids | {len(dup_ids)} |",
          f"| Duplicate records (same city, project, type, bedrooms, area, price) | {dup_records} |",
          f"| Duplicate descriptions | {dup_desc} |",
          f"| Duplicate property names | {dup_names} |",
          f"| JSON parse errors | {len(parse_errors)} |",
          f"| CSV files whose row count differs from JSON | {len(csv_mismatch)} |",
          f"| Records missing an optional field | {sum(missing.values())} |\n",
          table("By country", stats["by_country"]), table("By city", stats["by_city"]),
          table("By property type", stats["by_property_type"]),
          table("By listing type", stats["by_listing_type"]),
          table("By currency", stats["by_currency"]),
          "### By budget band (INR equivalent, sale listings)\n\n| Band | Records | Target | Met |\n| --- | --- | --- | --- |\n"
          + "\n".join(f"| {k} | {v['records']} | {v['target']} | {'yes' if v['met'] else 'NO'} |"
                      for k, v in band_rows.items()) + "\n",
          table("Nearby places by category", place_stats["by_category"]),
          table("By construction status", stats["by_construction_status"]),
          table("By availability", stats["by_availability"]),
          table("Files (JSON)", files)]
    (FOLDER / "dataset_report.md").write_text("\n".join(md), encoding="utf-8")
    print(f"{stats['result']}: {len(records)} records, {len(invalid)} invalid, "
          f"{len(dup_ids)} duplicate ids, {dup_records} duplicate records, "
          f"{dup_desc} duplicate descriptions")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
