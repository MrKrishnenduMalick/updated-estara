"""Release 3 dataset extension: budget-band filling, required fields, coherent synthetic
geography and the nearby-places dataset.

Everything here is SYNTHETIC DEMONSTRATION DATA. Localities have invented centres near their
city, properties sit around their locality, and every hospital, school, station or office is
an invented place at an invented position. Nothing is geocoded, surveyed or verified.

Records from generate.build() keep their prices, names and descriptions. This module adds
fields to every record from a random stream seeded by the record's ID, and adds new records
from its own random stream until each budget band reaches its target."""

from __future__ import annotations

import hashlib
import math
import random
from datetime import date

SQM = 10.7639
INR_PER_USD = 84.0

# ----------------------------------------------------------------------------- budget bands
# (low, high) in INR, minimum record target. Upper band is open.
LAKH, CRORE = 100_000, 10_000_000
BANDS = [
    ("₹20–30 lakh", 20 * LAKH, 30 * LAKH, 200),
    ("₹30–50 lakh", 30 * LAKH, 50 * LAKH, 250),
    ("₹50 lakh–1 crore", 50 * LAKH, 1 * CRORE, 300),
    ("₹1–2 crore", 1 * CRORE, 2 * CRORE, 300),
    ("₹2–5 crore", 2 * CRORE, 5 * CRORE, 300),
    ("₹5–10 crore", 5 * CRORE, 10 * CRORE, 250),
    ("₹10–20 crore", 10 * CRORE, 20 * CRORE, 250),
    ("₹20–50 crore", 20 * CRORE, 50 * CRORE, 250),
    ("₹50–100 crore", 50 * CRORE, 100 * CRORE, 200),
    ("₹100 crore and above", 100 * CRORE, 1_500 * CRORE, 200),
]
MARGIN = 1.04  # fill a little past each target


def band_of(inr: float) -> int | None:
    for i, (_, lo, hi, _) in enumerate(BANDS):
        if lo <= inr < hi or (i == len(BANDS) - 1 and inr >= lo):
            return i
    return None


# ----------------------------------------------------------------------------- geography
STATE = {
    "Kolkata": "West Bengal", "Howrah": "West Bengal", "Durgapur": "West Bengal",
    "Siliguri": "West Bengal", "Delhi": "Delhi", "Gurgaon": "Haryana",
    "Noida": "Uttar Pradesh", "Greater Noida": "Uttar Pradesh", "Ghaziabad": "Uttar Pradesh",
    "Lucknow": "Uttar Pradesh", "Mumbai": "Maharashtra", "Thane": "Maharashtra",
    "Navi Mumbai": "Maharashtra", "Pune": "Maharashtra", "Nagpur": "Maharashtra",
    "Nashik": "Maharashtra", "Alibaug": "Maharashtra", "Bengaluru": "Karnataka",
    "Mysuru": "Karnataka", "Hyderabad": "Telangana", "Chennai": "Tamil Nadu",
    "Coimbatore": "Tamil Nadu", "Ahmedabad": "Gujarat", "Surat": "Gujarat",
    "Vadodara": "Gujarat", "Jaipur": "Rajasthan", "Chandigarh": "Chandigarh",
    "Kochi": "Kerala", "Bhubaneswar": "Odisha", "Indore": "Madhya Pradesh",
    "Bhopal": "Madhya Pradesh", "Visakhapatnam": "Andhra Pradesh", "Dehradun": "Uttarakhand",
    "Guwahati": "Assam", "Patna": "Bihar", "Dubai": "Dubai", "Abu Dhabi": "Abu Dhabi",
    "London": "England", "Manchester": "England", "Birmingham": "England",
    "New York": "New York", "Houston": "Texas", "Dallas": "Texas", "Los Angeles": "California",
    "Chicago": "Illinois", "Toronto": "Ontario", "Vancouver": "British Columbia",
    "Singapore": "Singapore", "Sydney": "New South Wales", "Melbourne": "Victoria",
    "Lisbon": "Lisbon",
}
NEW_ANCHORS = {
    "Ghaziabad": (28.6692, 77.4538), "Durgapur": (23.5204, 87.3119),
    "Siliguri": (26.7271, 88.3953), "Nagpur": (21.1458, 79.0882), "Nashik": (19.9975, 73.7898),
    "Alibaug": (18.6414, 72.8722), "Mysuru": (12.2958, 76.6394),
    "Coimbatore": (11.0168, 76.9558), "Surat": (21.1702, 72.8311),
    "Vadodara": (22.3072, 73.1812), "Indore": (22.7196, 75.8577), "Bhopal": (23.2599, 77.4126),
    "Visakhapatnam": (17.6868, 83.2185), "Dehradun": (30.3165, 78.0322),
    "Guwahati": (26.1445, 91.7362), "Patna": (25.5941, 85.1376), "Dallas": (32.7767, -96.7970),
    "Melbourne": (-37.8136, 144.9631),
}
CC = {"India": "IN", "United Arab Emirates": "AE", "United Kingdom": "GB", "United States": "US",
      "Canada": "CA", "Singapore": "SG", "Australia": "AU", "Portugal": "PT"}
COUNTRY_CURRENCY = {"India": ("INR", "sqft"), "United Arab Emirates": ("AED", "sqft"),
                    "United Kingdom": ("GBP", "sqft"), "United States": ("USD", "sqft"),
                    "Canada": ("CAD", "sqft"), "Singapore": ("SGD", "sqft"),
                    "Australia": ("AUD", "sqm"), "Portugal": ("EUR", "sqm")}

# Band-filling localities: (country, city, locality, rate low, rate high [local currency per
# area unit], ring, kinds). Ring: core 1.5–6 km, mid 4–12 km, outer 14–26 km from the anchor.
# Kinds: "affordable" (studio, 1–2 BHK, plots), "mid" (apartments, houses), "luxury"
# (large apartments, penthouses, villas), "ultra" (luxury villas, estates, farmhouses),
# "commercial" (offices, retail, whole buildings). Rates are approximate demo levels only.
FILL = [
    # India: affordable and developing locations
    ("India", "Kolkata", "Barasat", 3600, 4800, "outer", "affordable"),
    ("India", "Kolkata", "Sonarpur", 3400, 4500, "outer", "affordable"),
    ("India", "Kolkata", "Baruipur", 3200, 4200, "outer", "affordable"),
    ("India", "Kolkata", "Madhyamgram", 3800, 4800, "outer", "affordable"),
    ("India", "Ghaziabad", "Raj Nagar Extension", 4500, 5800, "mid", "affordable"),
    ("India", "Mumbai", "Virar", 5500, 7000, "outer", "affordable"),
    ("India", "Mumbai", "Badlapur", 4800, 6200, "outer", "affordable"),
    ("India", "Pune", "Talegaon", 4500, 5800, "outer", "affordable"),
    ("India", "Bengaluru", "Hoskote", 5000, 6200, "outer", "affordable"),
    ("India", "Hyderabad", "Shamshabad", 4800, 6200, "outer", "affordable"),
    ("India", "Chennai", "Guduvanchery", 4500, 5800, "outer", "affordable"),
    ("India", "Ahmedabad", "Chandkheda", 4500, 5500, "mid", "affordable"),
    ("India", "Lucknow", "Faizabad Road", 4800, 6000, "mid", "affordable"),
    ("India", "Jaipur", "Jagatpura", 4500, 6000, "mid", "affordable"),
    ("India", "Kochi", "Aluva", 4500, 6000, "outer", "affordable"),
    ("India", "Chandigarh", "Kharar", 4500, 5800, "outer", "affordable"),
    ("India", "Indore", "Vijay Nagar", 5000, 7000, "mid", "affordable"),
    ("India", "Indore", "Rau", 3500, 4500, "outer", "affordable"),
    ("India", "Nagpur", "Wardha Road", 4500, 6000, "mid", "affordable"),
    ("India", "Nagpur", "Hingna", 3200, 4200, "outer", "affordable"),
    ("India", "Coimbatore", "Saravanampatti", 4500, 6000, "mid", "affordable"),
    ("India", "Surat", "Vesu", 5500, 7500, "mid", "affordable"),
    ("India", "Surat", "Pal", 4000, 5500, "mid", "affordable"),
    ("India", "Vadodara", "Gotri", 4000, 5500, "mid", "affordable"),
    ("India", "Visakhapatnam", "Madhurawada", 4500, 6000, "mid", "affordable"),
    ("India", "Durgapur", "City Centre", 3200, 4200, "core", "affordable"),
    ("India", "Siliguri", "Matigara", 3300, 4300, "mid", "affordable"),
    ("India", "Mysuru", "Vijayanagar", 4500, 6000, "mid", "affordable"),
    ("India", "Nashik", "Gangapur Road", 4500, 6000, "mid", "affordable"),
    ("India", "Dehradun", "Sahastradhara Road", 4500, 6000, "mid", "affordable"),
    ("India", "Guwahati", "Beltola", 4500, 6000, "mid", "affordable"),
    ("India", "Bhopal", "Hoshangabad Road", 3800, 5000, "mid", "affordable"),
    ("India", "Patna", "Bailey Road", 5000, 6500, "mid", "affordable"),
    ("India", "Kolkata", "Behala", 5000, 6500, "mid", "affordable"),
    ("India", "Howrah", "Bally", 4200, 5500, "mid", "affordable"),
    ("India", "Bhubaneswar", "Khandagiri", 4500, 5800, "mid", "affordable"),
    ("India", "Greater Noida", "Greater Noida West", 6000, 8000, "mid", "affordable"),
    # India: mid-market additions
    ("India", "Kolkata", "New Town", 6500, 8500, "mid", "mid"),
    ("India", "Kolkata", "Rajarhat", 5500, 7000, "mid", "mid"),
    ("India", "Indore", "Vijay Nagar", 5000, 7000, "mid", "mid"),
    ("India", "Coimbatore", "Race Course", 7500, 10000, "core", "mid"),
    ("India", "Surat", "Vesu", 5500, 7500, "mid", "mid"),
    ("India", "Nagpur", "Civil Lines", 8000, 11000, "core", "mid"),
    # India: luxury and ultra-luxury
    ("India", "Mumbai", "Malabar Hill", 80000, 130000, "core", "luxury"),
    ("India", "Mumbai", "Worli Sea Face", 70000, 120000, "core", "luxury"),
    ("India", "Mumbai", "Altamount Road", 100000, 140000, "core", "luxury"),
    ("India", "Mumbai", "Juhu", 55000, 85000, "mid", "luxury"),
    ("India", "Delhi", "Golf Links", 70000, 110000, "core", "luxury"),
    ("India", "Delhi", "Lutyens' Bungalow Zone", 90000, 150000, "core", "ultra"),
    ("India", "Delhi", "Chhatarpur Farms", 12000, 22000, "outer", "ultra"),
    ("India", "Delhi", "Sainik Farms", 9000, 16000, "mid", "ultra"),
    ("India", "Gurgaon", "Golf Course Road", 22000, 35000, "mid", "luxury"),
    ("India", "Bengaluru", "Lavelle Road", 30000, 45000, "core", "luxury"),
    ("India", "Bengaluru", "Sadashivanagar", 28000, 42000, "core", "ultra"),
    ("India", "Hyderabad", "Banjara Hills", 20000, 35000, "core", "luxury"),
    ("India", "Hyderabad", "Jubilee Hills", 18000, 30000, "core", "ultra"),
    ("India", "Kolkata", "Alipore", 25000, 40000, "core", "luxury"),
    ("India", "Kolkata", "Ballygunge", 15000, 22000, "core", "luxury"),
    ("India", "Chennai", "Boat Club Road", 35000, 60000, "core", "luxury"),
    ("India", "Alibaug", "Awas Beach", 9000, 15000, "mid", "ultra"),
    # India: commercial
    ("India", "Mumbai", "Bandra Kurla Complex", 35000, 55000, "core", "commercial"),
    ("India", "Mumbai", "Lower Parel", 30000, 45000, "core", "commercial"),
    ("India", "Gurgaon", "Cyber City", 15000, 22000, "mid", "commercial"),
    ("India", "Bengaluru", "Outer Ring Road", 10000, 15000, "mid", "commercial"),
    ("India", "Hyderabad", "HITEC City", 9000, 14000, "mid", "commercial"),
    ("India", "Kolkata", "Sector V Salt Lake", 9000, 13000, "mid", "commercial"),
    ("India", "Pune", "Hinjewadi", 7500, 10000, "outer", "commercial"),
    ("India", "Chennai", "OMR", 7000, 10000, "mid", "commercial"),
    # International: mid and affordable international
    ("United States", "Houston", "Midtown", 220, 300, "core", "mid"),
    ("United States", "Dallas", "Uptown", 350, 500, "core", "mid"),
    ("United States", "Dallas", "Plano", 220, 300, "outer", "mid"),
    ("United States", "Dallas", "Highland Park", 700, 1200, "core", "luxury"),
    ("United States", "Houston", "River Oaks", 600, 1000, "core", "luxury"),
    ("Australia", "Melbourne", "Southbank", 9000, 12000, "core", "mid"),
    ("Australia", "Melbourne", "Docklands", 8000, 10500, "core", "mid"),
    ("Australia", "Melbourne", "Toorak", 25000, 45000, "mid", "ultra"),
    ("United Kingdom", "Manchester", "City Centre", 380, 480, "core", "mid"),
    ("Canada", "Toronto", "North York", 900, 1150, "mid", "mid"),
    # International: luxury, ultra-luxury and commercial
    ("United Arab Emirates", "Dubai", "Emirates Hills", 4000, 8000, "mid", "ultra"),
    ("United Arab Emirates", "Dubai", "Palm Jumeirah", 3500, 6000, "mid", "ultra"),
    ("United Arab Emirates", "Dubai", "Jumeirah Bay Island", 5000, 9000, "core", "ultra"),
    ("United Arab Emirates", "Dubai", "Downtown Dubai", 2800, 4200, "core", "luxury"),
    ("United Arab Emirates", "Dubai", "Business Bay", 2000, 2800, "core", "commercial"),
    ("United Arab Emirates", "Abu Dhabi", "Saadiyat Island", 2500, 4000, "mid", "ultra"),
    ("United Kingdom", "London", "Mayfair", 2500, 4500, "core", "ultra"),
    ("United Kingdom", "London", "Belgravia", 2500, 4200, "core", "ultra"),
    ("United Kingdom", "London", "Knightsbridge", 2300, 4000, "core", "luxury"),
    ("United Kingdom", "London", "Kensington", 1500, 2200, "core", "luxury"),
    ("United Kingdom", "London", "City of London", 1200, 1800, "core", "commercial"),
    ("United States", "New York", "Tribeca", 2500, 4000, "core", "luxury"),
    ("United States", "New York", "Central Park South", 3500, 7000, "core", "ultra"),
    ("United States", "New York", "Midtown Manhattan", 1500, 2200, "core", "commercial"),
    ("United States", "Los Angeles", "Beverly Hills", 1500, 3000, "mid", "ultra"),
    ("United States", "Los Angeles", "Bel Air", 1800, 3200, "mid", "ultra"),
    ("Canada", "Toronto", "Bridle Path", 1800, 3000, "mid", "ultra"),
    ("Canada", "Toronto", "Yorkville", 1600, 2600, "core", "luxury"),
    ("Canada", "Vancouver", "West Point Grey", 1800, 2800, "mid", "ultra"),
    ("Singapore", "Singapore", "Sentosa Cove", 2000, 3000, "mid", "ultra"),
    ("Singapore", "Singapore", "Nassim Road", 3000, 4500, "core", "ultra"),
    ("Singapore", "Singapore", "Orchard", 2800, 3600, "core", "luxury"),
    ("Australia", "Sydney", "Point Piper", 40000, 70000, "mid", "ultra"),
    ("Australia", "Sydney", "Vaucluse", 30000, 55000, "mid", "ultra"),
    ("Australia", "Sydney", "Sydney CBD", 18000, 25000, "core", "commercial"),
]
KIND_TYPES = {
    "affordable": ["studio", "apartment", "flat", "plot", "independent_house"],
    "mid": ["apartment", "flat", "duplex", "independent_house", "townhouse", "villa", "studio"],
    "luxury": ["luxury_apartment", "penthouse", "villa", "duplex", "apartment"],
    "ultra": ["luxury_villa", "premium_estate", "farmhouse", "villa", "penthouse"],
    "commercial": ["office", "retail", "commercial_building"],
}
TYPE_FACTOR = {"luxury_apartment": 1.28, "penthouse": 1.45, "villa": 1.15,
               "independent_house": 1.05, "duplex": 1.1, "studio": 1.08, "plot": 0.55,
               "office": 0.95, "retail": 1.35, "townhouse": 1.0, "luxury_villa": 1.0,
               "farmhouse": 1.0, "premium_estate": 1.0, "commercial_building": 1.0}
# Area ranges (sq ft) used when filling bands; larger than the base generator for luxury.
FILL_AREA = {"studio": (350, 560), "apartment": (520, 2900), "flat": (520, 1950),
             "luxury_apartment": (1500, 6500), "penthouse": (2600, 12000),
             "villa": (2400, 9000), "independent_house": (900, 4200), "duplex": (1900, 3600),
             "townhouse": (1300, 2800), "plot": (1000, 5400), "office": (450, 12000),
             "retail": (280, 4000), "luxury_villa": (5000, 25000), "farmhouse": (20000, 90000),
             "premium_estate": (20000, 120000), "commercial_building": (15000, 300000)}
# Land-heavy types are only plausible where land exists: farmhouses on the city fringe,
# estates in bungalow zones or villa communities.
NOT_IN = {"farmhouse": {"core"}, "plot": {"core"}}
BED_AREA = {1: 520, 2: 820, 3: 1180, 4: 1750, 5: 2600, 6: 3800}
TYPE_BEDS = {"apartment": (1, 4), "flat": (1, 3), "luxury_apartment": (2, 6),
             "penthouse": (3, 6), "villa": (3, 6), "independent_house": (1, 5),
             "duplex": (3, 5), "townhouse": (2, 4), "studio": (0, 0), "luxury_villa": (4, 8),
             "farmhouse": (3, 6), "premium_estate": (5, 10)}


def beds_for(ptype: str, area_sqft: float, rng: random.Random) -> int | None:
    if ptype not in TYPE_BEDS:
        return None
    lo, hi = TYPE_BEDS[ptype]
    if ptype in ("luxury_villa", "farmhouse", "premium_estate"):
        return rng.randint(lo, hi)
    fit = max([b for b, a in BED_AREA.items() if a <= area_sqft * (0.7 if ptype == "villa" else 1)]
              or [1])
    return max(lo, min(hi, fit))


def _h(*parts: object) -> random.Random:
    return random.Random(int(hashlib.sha256("|".join(map(str, parts)).encode()).hexdigest()[:16], 16))


RING = {"core": (1.5, 6.0), "mid": (4.0, 12.0), "outer": (14.0, 26.0)}


def offset(lat: float, lon: float, km: float, bearing: float) -> tuple[float, float]:
    dlat = km / 111.0 * math.cos(bearing)
    dlon = km / (111.0 * max(0.2, math.cos(math.radians(lat)))) * math.sin(bearing)
    return lat + dlat, lon + dlon


def haversine_km(a: tuple[float, float], b: tuple[float, float]) -> float:
    la1, lo1, la2, lo2 = map(math.radians, (*a, *b))
    h = math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2
    return 6371.0 * 2 * math.asin(math.sqrt(h))


# ----------------------------------------------------------------------------- band filling
def fill_bands(records: list[dict], make_property, anchors: dict, usd_rates: dict,
               yields: dict, proj_words: tuple, dev_words: tuple, seed: int) -> list[dict]:
    """Add sale records until every band reaches its target. Each new record's price comes
    from a locality rate inside that locality's range and an area inside the type's range."""
    rng = random.Random(seed + 7)
    counts = [0] * len(BANDS)
    for r in records:
        if r["price_period"] == "total":
            b = band_of(to_inr(r["price"], r["currency"], usd_rates))
            if b is not None:
                counts[b] += 1
    used_proj = {(r["project_name"], r["city"]) for r in records}
    used_dev = {r["developer"] for r in records}
    used_names = {r["property_name"] for r in records}
    used_sig = {(r["city"], r["project_name"], r["property_type"], r["bedrooms"], r["area"],
                 r["price"]) for r in records}
    counters: dict[str, int] = {}
    for r in records:
        prefix, n = r["property_id"].rsplit("-", 1)
        counters[prefix] = max(counters.get(prefix, 0), int(n))
    projects: dict[tuple, list[dict]] = {}
    proj_a, proj_b = proj_words
    dev_a, dev_b = dev_words
    devs_by_country: dict[str, list[str]] = {}

    def developer(country: str) -> str:
        pool = devs_by_country.setdefault(country, [])
        if len(pool) < 5 or rng.random() < 0.12:
            for _ in range(500):
                name = f"{rng.choice(dev_a)} {rng.choice(dev_b)}"
                if name not in used_dev:
                    used_dev.add(name)
                    pool.append(name)
                    return name
        return rng.choice(pool)

    def project(seg: tuple, ptype: str) -> dict:
        country, city, loc, lo, hi, ring, kind = seg
        pkind = "commercial" if kind == "commercial" else (
            "land" if ptype == "plot" else "residential")
        key = (city, loc, pkind)
        pool = projects.setdefault(key, [])
        if pool and rng.random() < 0.75:
            return rng.choice(pool)
        for _ in range(500):
            name = f"{rng.choice(proj_a)} {rng.choice(proj_b[pkind])}"
            if (name, city) not in used_proj:
                used_proj.add((name, city))
                break
        status = rng.choices(["ready", "under_construction", "new_launch"], weights=[50, 38, 12])[0]
        p = {"name": name, "developer": developer(country), "locality": loc, "lo": lo, "hi": hi,
             "tier": rng.random(), "kind": pkind, "status": status, "towers": rng.randint(1, 5),
             "floors": rng.randint(8, 60 if kind in ("luxury", "commercial") else 30)}
        pool.append(p)
        return p

    # candidate (segment, type) pairs with their feasible INR price range
    cands = []
    for seg in FILL:
        country, city, loc, lo, hi, ring, kind = seg
        cur, unit = COUNTRY_CURRENCY[country]
        per_sqft = (lo / SQM, hi / SQM) if unit == "sqm" else (lo, hi)
        for t in KIND_TYPES[kind]:
            if ring in NOT_IN.get(t, set()):
                continue
            a_lo, a_hi = FILL_AREA[t]
            f = TYPE_FACTOR.get(t, 1.0)
            pmin = to_inr(a_lo * per_sqft[0] * f, cur, usd_rates)
            pmax = to_inr(a_hi * per_sqft[1] * f, cur, usd_rates)
            cands.append((seg, t, per_sqft, f, pmin, pmax))
    out: list[dict] = []
    for b, (_, blo, bhi, target) in enumerate(BANDS):
        need = math.ceil(target * MARGIN) - counts[b]
        pool = [c for c in cands if c[5] > blo and c[4] < bhi]
        if not pool:
            raise RuntimeError(f"no plausible segment for band {BANDS[b][0]}")
        # spread across cities: weight each candidate by 1 / (candidates in its city)
        per_city: dict[str, int] = {}
        for c in pool:
            per_city[c[0][1]] = per_city.get(c[0][1], 0) + 1
        weights = [1 / per_city[c[0][1]] for c in pool]
        made, tries = 0, 0
        while made < need:
            tries += 1
            if tries > need * 200:
                raise RuntimeError(f"could not fill band {BANDS[b][0]}")
            seg, t, (r_lo, r_hi), f, pmin, pmax = rng.choices(pool, weights=weights)[0]
            country, city, loc, *_ = seg
            cur, unit = COUNTRY_CURRENCY[country]
            lo_i, hi_i = max(blo, pmin), min(bhi, pmax)
            target_inr = math.exp(rng.uniform(math.log(lo_i), math.log(hi_i)))
            target_local = target_inr / INR_PER_USD * usd_rates[cur]
            a_lo, a_hi = FILL_AREA[t]
            rate_lo = max(r_lo, target_local / (a_hi * f))
            rate_hi = min(r_hi, target_local / (a_lo * f))
            if rate_lo > rate_hi:
                continue
            rate = rng.uniform(rate_lo, rate_hi)
            area_sqft = target_local / (rate * f)
            p = project(seg, t)
            city_code = "".join(w[0] for w in city.split()).upper() if " " in city else city[:3].upper()
            prefix = f"EST-{CC[country]}-{city_code}"
            pid = f"{prefix}-{counters.get(prefix, 0) + 1:04d}"
            # make_property works per unit area in the market's unit
            unit_rate = rate * SQM if unit == "sqm" else rate
            rec = make_property(rng, pid, group_for(country, city), country, city, cur, unit, p, t,
                                yields[country], force={"area_sqft": area_sqft, "rate": unit_rate,
                                                        "beds": beds_for(t, area_sqft, rng)})
            inr = to_inr(rec["price"], cur, usd_rates)
            if band_of(inr) != b:
                continue  # floor and furnishing premiums moved it out of the band: try again
            sig = (city, rec["project_name"], t, rec["bedrooms"], rec["area"], rec["price"])
            if rec["property_name"] in used_names or sig in used_sig:
                continue
            used_names.add(rec["property_name"])
            used_sig.add(sig)
            counters[prefix] = counters.get(prefix, 0) + 1
            rec["_fill"] = {"band": BANDS[b][0], "ring": seg[5], "kind": seg[6]}
            out.append(rec)
            made += 1
    return out


# Typical family homes (2 and 3 BHK apartments) in the main residential localities of the
# Indian metros: the searches buyers actually make ("3 BHK near New Town under 90 lakh") must
# find a realistic spread. (city, locality, bedrooms -> count)
COVERAGE = [
    ("Kolkata", "New Town", {2: 10, 3: 14}), ("Kolkata", "Rajarhat", {2: 10, 3: 12}),
    ("Kolkata", "Salt Lake", {2: 4, 3: 6}), ("Kolkata", "EM Bypass", {2: 6, 3: 8}),
    ("Kolkata", "Behala", {2: 6, 3: 8}), ("Kolkata", "Madhyamgram", {2: 4, 3: 4}),
    ("Kolkata", "Sonarpur", {2: 4, 3: 4}), ("Howrah", "Shibpur", {2: 4, 3: 4}),
    ("Bengaluru", "Whitefield", {2: 6, 3: 6}), ("Bengaluru", "Sarjapur Road", {2: 6, 3: 6}),
    ("Bengaluru", "Electronic City", {2: 5, 3: 5}), ("Pune", "Wakad", {2: 5, 3: 5}),
    ("Pune", "Hinjewadi", {2: 5, 3: 5}), ("Hyderabad", "Kondapur", {2: 5, 3: 5}),
    ("Hyderabad", "Miyapur", {2: 5, 3: 5}), ("Chennai", "OMR", {2: 5, 3: 5}),
    ("Chennai", "Porur", {2: 5, 3: 5}), ("Noida", "Sector 150", {2: 4, 3: 4}),
    ("Gurgaon", "Sohna Road", {2: 4, 3: 4}), ("Mumbai", "Borivali", {2: 4, 3: 3}),
    ("Navi Mumbai", "Kharghar", {2: 4, 3: 4}), ("Thane", "Ghodbunder Road", {2: 4, 3: 4}),
]
HOME_AREA = {2: (820, 1250), 3: (1150, 1650)}


def fill_coverage(records: list[dict], make_property, markets: list, usd_rates: dict,
                  yields: dict, proj_words: tuple, dev_words: tuple, seed: int) -> list[dict]:
    rng = random.Random(seed + 11)
    rates = {(city, loc): (lo, hi) for _, _, city, _, _, _, locs in markets for loc, lo, hi in locs}
    rates.update({(s[1], s[2]): (s[3], s[4]) for s in FILL})
    used_names = {r["property_name"] for r in records}
    used_proj = {(r["project_name"], r["city"]) for r in records}
    counters: dict[str, int] = {}
    for r in records:
        prefix, n = r["property_id"].rsplit("-", 1)
        counters[prefix] = max(counters.get(prefix, 0), int(n))
    by_loc: dict[tuple[str, str], list[dict]] = {}
    for r in records:
        by_loc.setdefault((r["city"], r["locality"]), []).append(r)
    proj_a, proj_b = proj_words
    dev_a, dev_b = dev_words
    out = []
    for city, loc, beds_counts in COVERAGE:
        lo, hi = rates[(city, loc)]
        devs = sorted({r["developer"] for r in by_loc.get((city, loc), [])}) or [
            f"{rng.choice(dev_a)} {rng.choice(dev_b)}"]
        projects = []
        for _ in range(3):
            for _ in range(200):
                name = f"{rng.choice(proj_a)} {rng.choice(proj_b['residential'])}"
                if (name, city) not in used_proj:
                    used_proj.add((name, city))
                    break
            projects.append({"name": name, "developer": rng.choice(devs), "locality": loc,
                             "lo": lo, "hi": hi, "tier": rng.random(), "kind": "residential",
                             "status": rng.choices(["ready", "under_construction", "new_launch"],
                                                   weights=[55, 35, 10])[0],
                             "towers": rng.randint(2, 6), "floors": rng.randint(8, 24)})
        city_code = "".join(w[0] for w in city.split()).upper() if " " in city else city[:3].upper()
        prefix = f"EST-IN-{city_code}"
        for beds, n in beds_counts.items():
            made = 0
            while made < n:
                p = rng.choice(projects)
                area = rng.uniform(*HOME_AREA[beds])
                rate = rng.uniform(lo, lo + (hi - lo) * 0.7)
                pid = f"{prefix}-{counters.get(prefix, 0) + 1:04d}"
                rec = make_property(rng, pid, group_for("India", city), "India", city, "INR",
                                    "sqft", p, rng.choice(["apartment", "apartment", "flat"]),
                                    yields["India"], force={"area_sqft": area, "rate": rate,
                                                            "beds": beds})
                if rec["property_name"] in used_names:
                    continue
                used_names.add(rec["property_name"])
                counters[prefix] = counters.get(prefix, 0) + 1
                out.append(rec)
                made += 1
    return out


def group_for(country: str, city: str) -> str:
    if country == "India":
        return {"Kolkata": "india/kolkata", "Howrah": "india/kolkata", "Delhi": "india/delhi_ncr",
                "Gurgaon": "india/delhi_ncr", "Noida": "india/delhi_ncr",
                "Greater Noida": "india/delhi_ncr", "Ghaziabad": "india/delhi_ncr",
                "Mumbai": "india/mumbai", "Thane": "india/mumbai", "Navi Mumbai": "india/mumbai",
                "Alibaug": "india/mumbai", "Pune": "india/pune", "Bengaluru": "india/bengaluru",
                "Hyderabad": "india/hyderabad", "Chennai": "india/chennai"}.get(city, "india/other_india")
    return {"United Arab Emirates": "international/dubai", "United Kingdom": "international/uk",
            "United States": "international/usa", "Canada": "international/canada"}.get(
        country, "international/other_international")


def to_inr(amount: float, currency: str, usd_rates: dict) -> float:
    return amount / usd_rates[currency] * INR_PER_USD


# ----------------------------------------------------------------------------- places
PLACE_WORDS = ["Silverleaf", "Riverside", "Northfield", "Greenacre", "Lakeshore", "Hillcrest",
               "Maplewood", "Sunfield", "Brookside", "Cedarview", "Oakridge", "Pinegrove",
               "Clearwater", "Stonebridge", "Fairhaven", "Willowbank", "Ashford", "Kingsley",
               "Meadowbrook", "Elmwood", "Harborview", "Rosehill", "Bluebell", "Westbrook",
               "Amberley", "Larkfield", "Copperleaf", "Ivywood", "Moonstone", "Starling"]
CATEGORIES = {
    # category: (per locality, suffixes, near km range)
    "hospital": (2, ["Multispeciality Hospital", "General Hospital", "Care Hospital"], (0.4, 4.5)),
    "clinic": (2, ["Family Clinic", "Health Clinic", "Diagnostic Centre"], (0.2, 2.5)),
    "pharmacy": (2, ["Pharmacy", "Medicals"], (0.1, 1.8)),
    "school": (3, ["Public School", "International School", "High School"], (0.3, 3.5)),
    "college": (1, ["College", "Institute of Technology"], (0.8, 6.0)),
    "shopping_mall": (1, ["Mall", "Galleria", "Shopping Centre"], (0.8, 5.5)),
    "market": (2, ["Market", "Bazaar"], (0.2, 2.5)),
    "supermarket": (2, ["Supermarket", "Fresh Mart"], (0.2, 2.0)),
    "bus_stop": (3, ["Bus Stop"], (0.05, 1.0)),
    "park": (2, ["Park", "Gardens"], (0.2, 2.5)),
    "restaurant": (4, ["Kitchen", "Bistro", "Diner", "Café"], (0.1, 2.0)),
    "bank": (2, ["Bank Branch"], (0.2, 2.5)),
    "atm": (3, ["ATM"], (0.05, 1.5)),
    "office": (2, ["Office Park", "Business Centre"], (0.5, 5.0)),
}
CITY_LEVEL = {
    # category: (count per city, suffixes, km from anchor)
    "airport": (1, ["Airport"], (12.0, 30.0)),
    "railway_station": (3, ["Railway Station", "Junction"], (1.0, 12.0)),
    "metro_station": (0, ["Metro Station"], (0.0, 0.0)),  # placed per locality below
    "university": (2, ["University"], (3.0, 15.0)),
    "business_district": (2, ["Business District", "Financial District"], (1.0, 9.0)),
}
METRO = {"India": "Metro Station", "United Arab Emirates": "Metro Station",
         "United Kingdom": "Underground Station", "United States": "Subway Station",
         "Canada": "Transit Station", "Singapore": "MRT Station", "Australia": "Train Station",
         "Portugal": "Metro Station"}
NO_METRO = {"Durgapur", "Siliguri", "Nashik", "Alibaug", "Mysuru", "Coimbatore", "Surat",
            "Vadodara", "Visakhapatnam", "Dehradun", "Guwahati", "Bhopal", "Patna", "Indore",
            "Jaipur", "Chandigarh", "Bhubaneswar", "Nagpur", "Howrah"}
LABEL = {"hospital": "Hospital", "clinic": "Clinic", "pharmacy": "Pharmacy", "school": "School",
         "college": "College", "university": "University", "shopping_mall": "Shopping mall",
         "market": "Market", "supermarket": "Supermarket", "railway_station": "Railway station",
         "metro_station": "Metro station", "bus_stop": "Bus stop", "airport": "Airport",
         "park": "Park", "restaurant": "Restaurant", "bank": "Bank", "atm": "ATM",
         "office": "Office park", "business_district": "Business district"}
PLACE_NOTE = "SYNTHETIC DEMO PLACE — invented name and position, not a real facility"


# Approximate public centres of well-known localities (about 1 km accuracy), so that areas that
# are neighbours in reality are neighbours in the demo ("my office is in New Town" -> Rajarhat
# and Salt Lake are close). Property positions around them, and every facility, stay synthetic.
KNOWN_CENTRES = {
    ("Kolkata", "New Town"): (22.5806, 88.4610), ("Kolkata", "Salt Lake"): (22.5867, 88.4171),
    ("Kolkata", "Rajarhat"): (22.6208, 88.4497), ("Kolkata", "Ballygunge"): (22.5276, 88.3651),
    ("Kolkata", "EM Bypass"): (22.5176, 88.4006), ("Kolkata", "Behala"): (22.4986, 88.3109),
    ("Kolkata", "Alipore"): (22.5333, 88.3304), ("Kolkata", "Barasat"): (22.7215, 88.4847),
    ("Kolkata", "Sonarpur"): (22.4425, 88.4316), ("Kolkata", "Baruipur"): (22.3594, 88.4329),
    ("Kolkata", "Madhyamgram"): (22.6924, 88.4505), ("Kolkata", "Sector V Salt Lake"): (22.5735, 88.4331),
    ("Howrah", "Shibpur"): (22.5718, 88.3160), ("Howrah", "Bally"): (22.6496, 88.3405),
    ("Howrah", "Santragachi"): (22.5811, 88.2810),
    ("Mumbai", "Bandra West"): (19.0596, 72.8295), ("Mumbai", "Worli"): (19.0176, 72.8162),
    ("Mumbai", "Worli Sea Face"): (19.0105, 72.8150), ("Mumbai", "Andheri West"): (19.1364, 72.8296),
    ("Mumbai", "Powai"): (19.1176, 72.9060), ("Mumbai", "Borivali"): (19.2307, 72.8567),
    ("Mumbai", "Bandra Kurla Complex"): (19.0660, 72.8680), ("Mumbai", "Lower Parel"): (18.9953, 72.8302),
    ("Mumbai", "Malabar Hill"): (18.9548, 72.7985), ("Mumbai", "Altamount Road"): (18.9679, 72.8106),
    ("Mumbai", "Juhu"): (19.1075, 72.8263),
    ("Delhi", "Saket"): (28.5245, 77.2066), ("Delhi", "Vasant Vihar"): (28.5600, 77.1600),
    ("Delhi", "Dwarka"): (28.5921, 77.0460), ("Delhi", "Rohini"): (28.7495, 77.0565),
    ("Delhi", "Golf Links"): (28.5975, 77.2290), ("Gurgaon", "Golf Course Road"): (28.4520, 77.0960),
    ("Gurgaon", "Cyber City"): (28.4950, 77.0890), ("Noida", "Sector 62"): (28.6270, 77.3650),
    ("Bengaluru", "Whitefield"): (12.9698, 77.7500), ("Bengaluru", "Indiranagar"): (12.9784, 77.6408),
    ("Bengaluru", "Electronic City"): (12.8456, 77.6603), ("Bengaluru", "Hebbal"): (13.0358, 77.5970),
    ("Bengaluru", "Sarjapur Road"): (12.9100, 77.6850), ("Bengaluru", "Lavelle Road"): (12.9700, 77.5970),
    ("Hyderabad", "Gachibowli"): (17.4401, 78.3489), ("Hyderabad", "HITEC City"): (17.4474, 78.3762),
    ("Hyderabad", "Jubilee Hills"): (17.4300, 78.4070), ("Hyderabad", "Banjara Hills"): (17.4150, 78.4400),
    ("Hyderabad", "Kondapur"): (17.4600, 78.3600),
    ("Pune", "Hinjewadi"): (18.5913, 73.7389), ("Pune", "Baner"): (18.5590, 73.7868),
    ("Pune", "Kharadi"): (18.5515, 73.9348), ("Pune", "Koregaon Park"): (18.5362, 73.8940),
    ("Chennai", "OMR"): (12.9000, 80.2270), ("Chennai", "Anna Nagar"): (13.0850, 80.2101),
    ("Chennai", "Adyar"): (13.0012, 80.2565), ("Chennai", "Velachery"): (12.9750, 80.2210),
    ("Dubai", "Dubai Marina"): (25.0805, 55.1403), ("Dubai", "Downtown Dubai"): (25.1972, 55.2744),
    ("Dubai", "Palm Jumeirah"): (25.1124, 55.1390), ("Dubai", "Business Bay"): (25.1850, 55.2650),
    ("Dubai", "Jumeirah Village Circle"): (25.0600, 55.2100), ("Dubai", "Dubai Hills Estate"): (25.1100, 55.2500),
    ("London", "Canary Wharf"): (51.5054, -0.0235), ("London", "Kensington"): (51.4990, -0.1938),
    ("London", "Mayfair"): (51.5100, -0.1470), ("London", "Belgravia"): (51.4970, -0.1530),
    ("London", "Knightsbridge"): (51.5010, -0.1660), ("London", "Battersea"): (51.4790, -0.1460),
    ("London", "Stratford"): (51.5430, -0.0030), ("London", "City of London"): (51.5155, -0.0922),
    ("New York", "Tribeca"): (40.7163, -74.0086), ("New York", "Midtown Manhattan"): (40.7549, -73.9840),
    ("New York", "Williamsburg"): (40.7081, -73.9571), ("New York", "Long Island City"): (40.7447, -73.9485),
    ("New York", "Central Park South"): (40.7660, -73.9760),
}


def locality_centres(records: list[dict], anchors: dict) -> dict[tuple[str, str], tuple[float, float]]:
    rings = {(s[1], s[2]): s[5] for s in FILL}
    out = {}
    for r in records:
        key = (r["city"], r["locality"])
        if key in out:
            continue
        if key in KNOWN_CENTRES:
            out[key] = KNOWN_CENTRES[key]
            continue
        lat, lon = anchors[r["city"]]
        rr = _h("locality", *key)
        lo, hi = RING[rings.get(key, "mid")]
        out[key] = offset(lat, lon, rr.uniform(lo, hi), rr.uniform(0, 2 * math.pi))
    return out


def build_places(records: list[dict], anchors: dict, centres: dict) -> list[dict]:
    places: list[dict] = []
    seen_names: set[tuple[str, str]] = set()

    def add(cat: str, city: str, country: str, locality: str | None, lat: float, lon: float,
            name: str) -> None:
        cc = CC[country]
        pid = f"NP-{cc}-{len(places) + 1:05d}"
        rr = _h("addr", pid)
        places.append({
            "place_id": pid, "name": name, "category": cat, "category_label": LABEL[cat],
            "address": f"{rr.randint(1, 300)} {rr.choice(PLACE_WORDS)} Road, "
                       f"{locality + ', ' if locality else ''}{city}",
            "locality": locality, "city": city, "country": country,
            "latitude": round(lat, 7), "longitude": round(lon, 7),
            "data_source_type": "synthetic_demo", "demo_status": PLACE_NOTE})

    def name_for(rr: random.Random, city: str, suffix: str) -> str:
        for _ in range(200):
            n = f"{rr.choice(PLACE_WORDS)} {suffix}"
            if (n, city) not in seen_names:
                seen_names.add((n, city))
                return n
        n = f"{rr.choice(PLACE_WORDS)} {rr.randint(2, 99)} {suffix}"
        seen_names.add((n, city))
        return n

    cities = {}
    for r in records:
        cities.setdefault(r["city"], r["country"])
    for city, country in sorted(cities.items()):
        a = anchors[city]
        for cat, (n, suffixes, (dlo, dhi)) in CITY_LEVEL.items():
            for i in range(n):
                rr = _h("city", city, cat, i)
                lat, lon = offset(*a, rr.uniform(dlo, dhi), rr.uniform(0, 2 * math.pi))
                nm = f"{city} {suffixes[0]}" if cat == "airport" else name_for(rr, city, rr.choice(suffixes))
                add(cat, city, country, None, lat, lon, nm)
    for (city, locality), c in sorted(centres.items()):
        country = cities[city]
        for cat, (n, suffixes, (dlo, dhi)) in CATEGORIES.items():
            for i in range(n):
                rr = _h("loc", city, locality, cat, i)
                lat, lon = offset(*c, rr.uniform(dlo, dhi), rr.uniform(0, 2 * math.pi))
                add(cat, city, country, locality, lat, lon, name_for(rr, city, rr.choice(suffixes)))
        if city not in NO_METRO:
            rr = _h("metro", city, locality)
            if rr.random() < 0.8:
                lat, lon = offset(*c, rr.uniform(0.3, 2.8), rr.uniform(0, 2 * math.pi))
                add("metro_station", city, country, locality, lat, lon,
                    f"{locality} {METRO[country]}")
    return places


# ----------------------------------------------------------------------------- enrichment
MAINT = {"INR": (2.5, 8.0, "month", "per sq ft"), "AED": (12, 28, "year", "per sq ft"),
         "GBP": (2.5, 7.0, "year", "per sq ft"), "USD": (0.4, 1.4, "month", "per sq ft"),
         "CAD": (0.5, 1.1, "month", "per sq ft"), "SGD": (0.25, 0.6, "month", "per sq ft"),
         "AUD": (40, 110, "year", "per sq m"), "EUR": (1.5, 3.5, "month", "per sq m")}
LEGAL = {
    "ready": ["Completion and occupancy documents listed (demo data, not verified)",
              "Title documents listed (demo data, not verified)"],
    "under_construction": ["Project registration listed (demo data, not verified)",
                           "Building approvals listed (demo data, not verified)"],
    "new_launch": ["Project registration listed (demo data, not verified)",
                   "Launch approvals listed (demo data, not verified)"],
}
LAND_LEGAL = ["Land title and conversion documents listed (demo data, not verified)"]
SUBTYPE = {
    "apartment": ["mid-rise apartment", "high-rise apartment", "garden apartment"],
    "flat": ["walk-up flat", "mid-rise flat"], "luxury_apartment": ["sky residence", "sea-view residence", "branded residence"],
    "penthouse": ["sky penthouse", "duplex penthouse"], "villa": ["gated-community villa", "row villa"],
    "independent_house": ["bungalow", "row house", "detached house"], "duplex": ["duplex apartment", "duplex house"],
    "studio": ["compact studio", "serviced studio"], "townhouse": ["terraced townhouse", "end-of-terrace townhouse"],
    "plot": ["residential plot", "gated-community plot"], "office": ["office floor", "office suite"],
    "retail": ["high-street shop", "mall retail unit"], "investment_unit": ["serviced investment unit"],
    "mixed_use": ["live-work unit"], "luxury_villa": ["mansion", "waterfront villa", "golf-course villa"],
    "farmhouse": ["farmhouse estate", "weekend farmhouse"], "premium_estate": ["bungalow estate", "heritage estate"],
    "commercial_building": ["Grade A office building", "commercial tower", "retail building"],
}
UPDATED = date(2026, 12, 1)


def enrich(r: dict, centres: dict, places_by_city: dict, usd_rates: dict) -> dict:
    """Add the release 3 fields to one record (deterministic per property ID)."""
    rr = _h("enrich", r["property_id"])
    pid, ptype, cur = r["property_id"], r["property_type"], r["currency"]
    # coordinates around the locality's synthetic centre
    c = centres[(r["city"], r["locality"])]
    pr = _h("gps", pid)
    lat, lon = offset(*c, pr.uniform(0.05, 1.1), pr.uniform(0, 2 * math.pi))
    r["latitude"], r["longitude"] = round(lat, 7), round(lon, 7)
    r["location_source"] = ("synthetic_offset_from_approximate_locality_centre"
                            if (r["city"], r["locality"]) in KNOWN_CENTRES else
                            "synthetic_locality_offset")
    r["location_verified"] = False
    r["state"] = STATE.get(r["city"], "")
    r["subtype"] = rr.choice(SUBTYPE.get(ptype, [ptype.replace("_", " ")]))
    price = r["price"]
    r["price_min"] = price
    r["price_max"] = price if r["price_period"] == "month" else int(
        round(price * rr.uniform(1.03, 1.12), -3))
    r["price_inr"] = round(to_inr(price, cur, usd_rates))
    r["price_inr_note"] = "Converted at fixed demo rates (dataset_metadata.json); the local price is authoritative."
    floors = r.get("total_floors") or 0
    r["has_lift"] = bool(ptype in ("apartment", "flat", "luxury_apartment", "penthouse", "studio",
                                   "office", "commercial_building", "investment_unit", "mixed_use")
                         and floors >= 4) or (ptype in ("luxury_villa", "premium_estate") and rr.random() < 0.35)
    lo, hi, period, basis = MAINT[cur]
    if r["property_category"] != "land":
        r["maintenance"] = {"amount": round(rr.uniform(lo, hi), 2), "currency": cur,
                            "period": period, "basis": basis,
                            "note": "Illustrative demo estimate"}
    else:
        r["maintenance"] = None
    status = r["construction_status"]
    r["legal_status"] = rr.choice(LAND_LEGAL if r["property_category"] == "land" else LEGAL[status])
    y = (r.get("investment") or {}).get("estimated_gross_rental_yield_pct")
    if r["property_category"] == "land" or y is None:
        r["rental_potential"] = "not applicable"
    else:
        r["rental_potential"] = "high" if y >= 5 else ("medium" if y >= 3.4 else "low")
    r["investment_suitability"] = (
        "strong" if (y or 0) >= 5 and status == "ready" else
        "moderate" if (y or 0) >= 3.2 or r["property_category"] == "commercial" else "limited")
    r["data_updated_at"] = UPDATED.isoformat() + "T00:00:00Z"
    # nearest synthetic facilities, measured from the property's synthetic position
    near = nearest(r, places_by_city.get(r["city"], []))
    r["nearby_facilities"] = near
    by_cat = {n["category"]: n for n in near}
    transit = by_cat.get("metro_station") or by_cat.get("railway_station") or by_cat.get("bus_stop")
    conn = []
    if transit:
        conn.append(f"{transit['category_label']} — {transit['name']}: {transit['distance_km']} km")
    for cat in ("railway_station", "airport", "business_district"):
        if cat in by_cat and by_cat[cat] is not transit:
            n = by_cat[cat]
            conn.append(f"{n['category_label']} — {n['name']}: {n['distance_km']} km")
    conn.append(f"Main arterial road: {round(rr.uniform(0.2, 2.5), 1)} km")
    r["connectivity"] = conn
    r["nearby_landmarks"] = [
        f"{by_cat[cat]['category_label']} — {by_cat[cat]['name']}: {by_cat[cat]['distance_km']} km"
        for cat in ("hospital", "school", "shopping_mall", "park", "supermarket", "college",
                    "university") if cat in by_cat]
    # a quiet street depends on the synthetic setting: plots, houses and outer rings quieter
    t_km = transit["distance_km"] if transit else 3.0
    busy = r["property_category"] == "commercial" or t_km < 0.5
    quiet = not busy and (ptype in ("villa", "luxury_villa", "farmhouse", "premium_estate",
                                    "independent_house", "plot", "townhouse")
                          or t_km > 1.4 or rr.random() < 0.3)
    r["neighbourhood_character"] = "quiet" if quiet else ("busy" if busy else "moderate")
    r["neighbourhood_note"] = "Synthetic estimate from the demo setting, not a noise survey"
    r["image_references"] = [f"illustration:elevation/{ptype}/{pid}",
                             f"illustration:floorplan/{ptype}/{pid}"]
    r["image_note"] = "Demonstration illustration references, not photographs of a real property"
    return r


def nearest(r: dict, places: list[dict]) -> list[dict]:
    """Closest synthetic place in each category (straight-line distance)."""
    me = (r["latitude"], r["longitude"])
    best: dict[str, tuple[float, dict]] = {}
    for p in places:
        d = haversine_km(me, (p["latitude"], p["longitude"]))
        if p["category"] not in best or d < best[p["category"]][0]:
            best[p["category"]] = (d, p)
    out = []
    for cat in sorted(best):
        d, p = best[cat]
        out.append({"category": cat, "category_label": p["category_label"], "name": p["name"],
                    "place_id": p["place_id"], "distance_km": round(d, 1),
                    "synthetic": True})
    return out
