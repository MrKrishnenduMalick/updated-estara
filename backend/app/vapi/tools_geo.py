"""Location tools: what is near a property or an area, and how far apart places are.

Distances come from the property and place coordinates (PostGIS when available). The demo
places and positions are synthetic, and every result says so; Tara must say so too."""

from __future__ import annotations

from typing import Any

from app.geo import service as geo
from app.vapi.tools import PID, START_MESSAGES, N, S, ToolContext, _property, tool

START_MESSAGES.update(
    {
        "find_nearby_places": "Let me check what's nearby.",
        "distance_between_properties": "",
    }
)


async def _subject(ctx: ToolContext, ref: Any) -> Any:
    """The property named, else the one under discussion on this call."""
    lead = await ctx.lead()
    p = await _property(ctx.db, ref, lead.id) if ref else None
    if p is None and not ref:
        active = (ctx.call.state or {}).get("active")
        if active:
            p = await _property(ctx.db, active, lead.id)
    return p


@tool(
    "find_nearby_places",
    "Find hospitals, schools, metro or railway stations, malls, markets, parks, banks, offices, "
    "the airport and other facilities near a property (property_id, or the property being "
    "discussed) or near an area the buyer names (place, e.g. 'New Town'). Returns real "
    "distances from the stored coordinates, nearest first. Demo places are synthetic: say "
    "they are demo data, and never call them verified facilities.",
    {
        "what": S
        | {
            "description": "What to look for, in the buyer's words: 'hospital', "
            "'school', 'metro', 'shopping mall', 'anything nearby'"
        },
        "property_id": PID,
        "place": S | {"description": "An area or locality instead of a property, e.g. New Town"},
        "radius_km": N | {"description": "Search radius in km (default 3)"},
    },
    ["what"],
)
async def find_nearby_places(ctx: ToolContext, a: dict[str, Any]) -> dict[str, Any]:
    what = str(a.get("what") or "")
    cats = geo.categories_for(what)
    radius = float(a.get("radius_km") or 3)
    place = str(a.get("place") or "").strip()
    if place and not a.get("property_id"):
        centre = await geo.locality_centre(ctx.db, place)
        if centre is None:
            return {
                "status": "not_found",
                "message": f"I don't have a map position for '{place}'. Ask which area or "
                "property they mean.",
            }
        found = await geo.nearby(
            ctx.db,
            centre["latitude"],
            centre["longitude"],
            categories=cats or None,
            radius_km=radius,
            limit=6,
            per_category=None if len(cats) == 1 else 2,
        )
        return {
            "status": "ok",
            "near": f"{centre['name']}, {centre['city']} (approximate centre)",
            "searched": {"categories": cats or "all", "radius_km": radius},
            "places": found,
            "synthetic_data": any(f["synthetic"] for f in found),
            "disclosure": geo.SYNTHETIC_NOTE if any(f["synthetic"] for f in found) else None,
        }
    p = await _subject(ctx, a.get("property_id"))
    if p is None:
        return {
            "status": "needs_property",
            "message": "Which property or area do they mean? Ask before searching.",
        }
    out = await geo.property_nearby(ctx.db, p, categories=cats or None, radius_km=radius, limit=6)
    if not out["ok"]:
        return {"status": "unknown", "message": out["error"]}
    if cats and not out["places"]:
        n = out.get("nearest_outside_radius")
        out["message"] = (
            f"No {what} within {radius:g} km. The nearest is {n['name']} at {n['distance_km']} km."
            if n
            else f"No {what} found within 50 km in the data."
        )
    out["status"] = "ok"
    return out


@tool(
    "distance_between_properties",
    "Straight-line distance between two properties, plus which one is closer to each kind of "
    "facility (hospital, school, metro...). Use to compare locations or to answer 'how far "
    "is it from my office' (pass the office area as place).",
    {
        "property_a": PID,
        "property_b": PID,
        "place": S | {"description": "An area instead of property_b, e.g. the buyer's office area"},
    },
    ["property_a"],
)
async def distance_between_properties(ctx: ToolContext, a: dict[str, Any]) -> dict[str, Any]:
    lead = await ctx.lead()
    pa = await _property(ctx.db, a.get("property_a"), lead.id)
    if pa is None:
        return {"status": "not_found", "message": "I couldn't find that property."}
    place = str(a.get("place") or "").strip()
    if place and not a.get("property_b"):
        centre = await geo.locality_centre(ctx.db, place)
        c = geo.coords(pa)
        if centre is None or c is None:
            return {
                "status": "unknown",
                "message": "I don't have positions for both, so I can't measure that.",
            }
        km = geo.haversine_km(*c, centre["latitude"], centre["longitude"])
        return {
            "status": "ok",
            "from": pa.property_code,
            "to": centre["name"],
            "straight_line_km": round(km, 1),
            "note": "Straight-line distance to the area's approximate centre, not a driving route.",
            "synthetic_data": pa.data_source == "demo",
        }
    pb = await _property(ctx.db, a.get("property_b"), lead.id)
    if pb is None:
        return {"status": "needs", "message": "Which second property or area?"}
    out = await geo.distance_between(ctx.db, pa, pb)
    out["status"] = "ok" if out.pop("ok") else "unknown"
    out["note"] = "Straight-line distance, not a driving route."
    return out
