# ruff: noqa: E501  (regex patterns and multilingual phrase tables read better unwrapped)
"""Understanding one buyer message: facts, requirements, references and intents.

Deterministic (no model). Input is the canonical text from language.canonical(), so Hindi,
Hinglish and Bengali arrive with English glosses. Builds on the simulated call's extractor
(places from the live inventory, types, budget words) and adds what the consultant needs:

- requirements with priority (mandatory when the buyer marks it as a must) and source
  (explicit when stated; inferred from family cues such as "my parents live with me");
- corrections ("actually 1 crore, not 80 lakh"), rejections ("not the first one") and
  references ("the second one", "that one", "the one from last time");
- several intents at once plus the concern underneath (affordability, location fit, ...).
"""

from __future__ import annotations

import re
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app import vocab
from app.sim import engine as sim

MUST = (
    r"\b(must|has to|have to|need(s)? to be|non[- ]?negotiable|deal[- ]?breaker|mandatory|"
    r"essential|compulsory|only if|at any cost|no compromise)\b|¦.*\bmust\b"
)
NOT_MUST = (
    r"\bnot (a |really |strictly )?(must|mandatory|essential|compulsory|necessary)\b|"
    r"\bdoesn'?t have to\b|\bwould be (good|nice)\b|\bif possible\b|\bpreferably\b|\boptional\b|"
    r"\bzaroori nahi\b|\blagbe na\b"
)
PLACES = {
    "hospital": "near_hospital",
    "medical": "near_hospital",
    "clinic": "near_hospital",
    "school": "near_school",
    "metro": "near_metro",
    "station": "near_metro",
    "airport": "near_airport",
    "park": "near_park",
    "supermarket": "near_supermarket",
    "market": "near_supermarket",
    "office": "near_business_district",
    "it park": "near_business_district",
    "business district": "near_business_district",
}
_NEAR = re.compile(
    r"(?:near|close to|next to|walking distance (?:to|from|of)|close by|nearby|within\s+(\d+(?:\.\d+)?)\s*(?:km|kms|kilometres?|kilometers?)\s+(?:of|from)|"
    r"(\d+(?:\.\d+)?)\s*(?:km|kms)\s+(?:from|of))\s+(?:a |an |the |good |some )?"
    r"(hospital|medical|clinic|school|metro|station|airport|park|supermarket|market|office|it park|business district)"
)
_NEAR_KM = re.compile(
    r"\b(hospital|school|metro|airport|park|supermarket|market|office)s?(?:\s+(?:station|stop))?\s+(?:is\s+|must be\s+|should be\s+|has to be\s+|needs to be\s+)?(?:within|under|less than)\s+(\d+(?:\.\d+)?)\s*(?:km|kms)"
)
_NEAR_REV = re.compile(
    r"\b(hospital|school|metro|airport|park|supermarket|market)s?\b[^.?!|]{0,25}\b(near|nearby|close|paas|kache|kachhe)\b"
)
ORDINAL = {
    "first": 0,
    "1st": 0,
    "second": 1,
    "2nd": 1,
    "third": 2,
    "3rd": 2,
    "fourth": 3,
    "4th": 3,
    "last": -1,
}
_REF_ORD = re.compile(
    r"\b(?:the )?(first|1st|second|2nd|third|3rd|fourth|4th|last)(?: one| option| property| flat| home| project)?\b"
)
_REF_PRONOUN = re.compile(
    r"\b(it|its|that one|this one|that flat|that property|this property|that project|the same one|"
    r"there|that place|this flat)\b"
)
_REF_OTHER = re.compile(r"\b(the other one|other one|the other|another one)\b")
_REF_PAST = re.compile(
    r"\b(last time|previous call|last call|you (told|mentioned|said|suggested) (me )?(earlier|before|last time)|"
    r"earlier you|pichhli baar|pichli baar|gotobar|age bolechhilen)\b"
)
_CORRECTION = re.compile(
    r"\b(actually|sorry,? i meant|i meant|correction|i mean|not .{1,20}, (?:but )?|change (it|my \w+) to|"
    r"make it|instead of|no no|nahi nahi|galti|bhul bolechhi|update my)\b"
)
_REJECT = re.compile(
    r"\b(don'?t like|do not like|not interested in|not keen on|reject|skip|remove|drop|not for me|"
    r"rule out|no to)\b[^.?!]{0,40}|\bnot interested\b|¦.*\bnot interested\b"
)
_CODE = re.compile(r"\b(EST-[A-Z]{2}-[A-Z]{2,3}-\d{4})\b", re.I)
_WORK = re.compile(
    r"\b(?:my|our|his|her|husband'?s|wife'?s)\s+(?:office|workplace|work ?place|work|company|job|"
    r"college|daughter'?s school|son'?s school)\s+(?:is\s+|are\s+)?(?:located\s+)?(?:in|at|near|close to|around)\s+"
    r"(?P<place>[a-z][a-z .'-]{1,40}?)(?=[.,;!?¦]|\s+(?:so|and|but|because|which|where)\b|$)"
    r"|\b(?:near|close to)\s+(?P<place2>[a-z][a-z .'-]{1,30}?)\s+(?:because|as|since)\s+(?:my|our)\s+"
    r"(?:office|workplace|work)"
)
_FEATURES = {
    "lift": r"\b(lift|elevator)s?\b",
    "quiet_area": r"\b(peaceful|quiet|calm|silent|less noisy|not noisy|shant|shanti)\b(?! enclave)",
    "parking": r"\b(car )?parking( space| slot)?\b",
}
_RANGE = re.compile(
    r"\b(?:between|from)?\s*₹?\s*(?P<a>\d+(?:\.\d+)?)\s*(?P<u1>lakh|lakhs|lac|crore|crores|cr|k|m|million)?\s*"
    r"(?:and|to|-|–)\s*₹?\s*(?P<b>\d+(?:\.\d+)?)\s*(?P<u2>lakh|lakhs|lac|crore|crores|cr|k|m|million)\b"
)
_RANGE_ANY = re.compile(
    r"\bbetween\s+(?P<a>[₹$£]?\s*[\d][\d,.]*\s*(?:[a-z]+\s*){0,2}?)\s+(?:and|to)\s+"
    r"(?P<b>[₹$£]?\s*[\d][\d,.]*\s*(?:lakh|lakhs|crore|crores|million|thousand|k|m|cr)?"
    r"\s*(?:dirhams?|aed|pounds?|gbp|dollars?|usd|rupees?|inr)?)"
)
_DOWN = re.compile(
    r"\b(?P<pct>\d{1,2})\s*(?:%|percent)\s*(?:upfront|up front|down ?payment|downpayment|in cash|advance|initially|now)"
    r"|\b(?:down ?payment|upfront|up front|advance)\s*(?:of|is|:)?\s*(?:about|around)?\s*(?P<amt>₹?\s*\d+(?:\.\d+)?\s*(?:lakh|lakhs|crore|cr|k|m)?)"
    r"|\bpay\s+(?P<amt2>₹?\s*\d+(?:\.\d+)?\s*(?:lakh|lakhs|crore|cr|k|m)?)\s+(?:upfront|up front|down|in advance)"
)


def _place_in(raw: str | None, out: dict[str, Any]) -> str | None:
    """Normalise a place named in free text to a known locality or city when possible."""
    if not raw:
        return None
    raw = raw.strip(" .'-")
    for k in ("locality", "city"):
        v = out.get(k)
        if v and v.lower() in raw:
            return v
    return raw.title() if 2 <= len(raw) <= 40 else None


async def facts(db: AsyncSession, text: str) -> dict[str, Any]:
    """Everything stated in one message (canonical text)."""
    t = text.lower()
    head = t.split("¦")[0]
    # A property code ("EST-IN-KOL-0033") is not an amount, a bedroom count or a place.
    out = await sim.extract(db, _CODE.sub(" ", text))
    # "flexible up to 10%" is a flexible budget with a ceiling, not a maximum.
    if "budget" in out and re.search(
        r"\b(flexible|stretch|can go (a bit |a little )?(higher|more|up)|bit more|little more)\b", t
    ):
        out["budget_type"] = "flexible"
        sm = re.search(r"(\d{1,2})\s*(?:%|percent)", t)
        if sm:
            out["stretch_percent"] = int(sm.group(1))
    # An amount in a claim about a property ("you said it was 90 lakh") is not the buyer's
    # budget: never store it as one.
    if (
        "budget" in out
        and re.search(
            r"\b(you (said|told|quoted|mentioned)|was it|is it really|price of|cost of|priced at|"
            r"it costs?|it was|that was)\b",
            head,
        )
        and not re.search(r"\b(my budget|i can (spend|afford|pay)|our budget)\b", head)
    ):
        out.pop("budget", None)
        out.pop("budget_type", None)
        out["claimed_amount"] = True
    # "within 90 lakh" is a budget ceiling, not a timeline.
    tl = str(out.get("timeline") or "")
    if re.search(r"\b(lakh|lakhs|lac|crore|cr|million|k)\b", tl):
        out.pop("timeline", None)
        if out.get("budget") and out.get("budget_type") in (None, "preferred"):
            out["budget_type"] = "maximum"
    # sim.extract reads "family/parents/kids" as purpose; keep that, the cues below add needs.
    reqs: list[dict[str, Any]] = []
    must_here = bool(re.search(MUST, t)) and not re.search(NOT_MUST, t)
    seen: set[str] = set()
    # A question about a home already shown ("is there a hospital near the first one?",
    # "first wale ke paas hospital hai kya?") asks; it does not add a requirement.
    # In Hindi or Bengali script the reference ("पहले वाले", "প্রথমটা") is read from its gloss.
    ref_scope = head if re.search(r"[a-z]{3}", head) else t
    asks_about_property = bool(
        (_REF_ORD.search(ref_scope) or _REF_PRONOUN.search(head) or _CODE.search(text))
        and (
            re.match(r"\s*(is|does|will|when|can|has|what|and|are)\b|.*\?\s*$", head)
            or re.search(r"\b(kya|ki)\s*\??\s*$|(क्या|কি)", head)
        )
    )
    if asks_about_property and re.search(
        r"\b(near|nearby|close|paas|kache|kachhe|how far)\b|के पास|কাছে", t
    ):
        out["asks_nearby"] = True
        seen.update(PLACES.values())
    for m in _NEAR.finditer(t):
        km = m.group(1) or m.group(2)
        key = PLACES[m.group(3)]
        if key in seen:
            continue
        seen.add(key)
        reqs.append(
            {
                "key": key,
                "value": f"within {km} km" if km else "nearby",
                "priority": "mandatory" if must_here else "strong",
                "source": "explicit",
            }
        )
    for m in _NEAR_KM.finditer(t):
        key = PLACES.get(m.group(1))
        if key and key not in seen:
            seen.add(key)
            reqs.append(
                {
                    "key": key,
                    "value": f"within {m.group(2)} km",
                    "priority": "mandatory" if must_here else "strong",
                    "source": "explicit",
                }
            )
    for m in re.finditer(
        r"\b(hospital|school|metro|airport|park|supermarket|market)s?\s+access\b"
        r"|\baccess to (?:a |an |the |good )?(hospital|school|metro|airport|park|supermarket|market)",
        t,
    ):
        key = PLACES.get(m.group(1) or m.group(2))
        if key and key not in seen:
            seen.add(key)
            reqs.append(
                {
                    "key": key,
                    "value": "nearby",
                    "priority": "mandatory" if must_here else "strong",
                    "source": "explicit",
                }
            )
    for m in _NEAR_REV.finditer(t):
        key = PLACES.get(m.group(1))
        if key and key not in seen:
            seen.add(key)
            reqs.append(
                {
                    "key": key,
                    "value": "nearby",
                    "priority": "mandatory" if must_here else "strong",
                    "source": "explicit",
                }
            )
    # Family cues: a likely need, recorded as inferred until the buyer confirms it.
    if (
        "near_hospital" not in seen
        and re.search(
            r"\b(parents|elderly|old (father|mother|parents)|senior citizens?|my (father|mother) (lives|stays|will live))\b",
            t,
        )
        and re.search(r"\b(live|stay|living|staying|with me|with us|move in|parents)\b", head)
    ):
        reqs.append(
            {
                "key": "near_hospital",
                "value": "nearby",
                "priority": "strong",
                "source": "inferred",
                "note": "elderly parents will live there",
            }
        )
    if (
        "near_school" not in seen
        and re.search(r"\b(kids|children|son|daughter|school[- ]going)\b", t)
        and not re.search(r"\bno (kids|children)\b", t)
    ):
        reqs.append(
            {
                "key": "near_school",
                "value": "nearby",
                "priority": "strong",
                "source": "inferred",
                "note": "children in the family",
            }
        )
    if asks_about_property:
        out.pop("amenities", None)  # "does it have parking?" asks; it doesn't require
    if not asks_about_property and re.search(
        r"\b(ready to move|ready[- ]possession|move in immediately|immediate possession)\b", t
    ):
        reqs.append(
            {
                "key": "ready_to_move",
                "value": "yes",
                "priority": "mandatory" if must_here else "strong",
                "source": "explicit",
            }
        )
    pm = re.search(
        r"\bpossession (?:by|before|within|in)\s+((?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)\w*\s+20\d\d|20\d\d|\d+\s+(?:months?|years?))",
        t,
    )
    if pm and not asks_about_property:
        reqs.append(
            {
                "key": "possession_by",
                "value": pm.group(1),
                "priority": "mandatory" if must_here else "strong",
                "source": "explicit",
            }
        )
    # A must-have marker attaches to what it qualifies: "must be 3 BHK", "3 BHK is a must",
    # "has to be in Salt Lake". A sentence like "near a hospital, it's a must" makes only the
    # hospital mandatory.
    if out.get("bedrooms") is not None and re.search(
        r"(must be|has to be|need exactly|exactly|only|minimum|at least)\s+\d\s*bhk|"
        r"\b(i|we) (need|require)\s+(?:a\s+|an\s+)?\d\s*bhk|"
        r"\d\s*bhk\s+(?:is\s+)?(?:a\s+)?(must|mandatory|non[- ]?negotiable|only|compulsory)",
        t,
    ):
        reqs.append(
            {
                "key": "bedrooms",
                "value": str(out["bedrooms"]),
                "priority": "mandatory",
                "source": "explicit",
            }
        )
    place = out.get("locality") or out.get("city")
    if place and re.search(
        rf"(must be|has to be|need it|only|strictly)\s+(in|at|around)\s+{re.escape(place.lower())}|"
        rf"{re.escape(place.lower())}\s+(only|is a must|is mandatory)",
        t,
    ):
        reqs.append(
            {"key": "location", "value": place, "priority": "mandatory", "source": "explicit"}
        )
    # Where the buyer works (a place to measure distance from), not where they want to buy.
    wm = _WORK.search(t)
    if wm:
        place = _place_in(wm.group("place") or wm.group("place2"), out)
        if place:
            work_only = not re.search(
                rf"\b(in|at|around|near|close to)\s+{re.escape(place.lower())}\b(?![^.?!]*\b(office|work))",
                t.replace(wm.group(0), " "),
            ) and not re.search(r"\b(preferably|prefer|want|looking)\b[^.?!]*\bin\b", head)
            if wm.group("place2"):
                work_only = False  # "near New Town because my office is there": live there too
            if work_only and (out.get("locality") or "").lower() == place.lower():
                out.pop("locality", None)
            if out.get("property_type") in ("office",) and not re.search(
                r"\b(buy|want|need|looking for|lease|rent)\s+(an? )?office (space|unit)?", t
            ):
                out.pop("property_type", None)
            km = re.search(r"(\d+(?:\.\d+)?)\s*(?:km|kms)\b", t)
            reqs.append(
                {
                    "key": "workplace",
                    "value": place + (f" within {km.group(1)} km" if km else ""),
                    "priority": "mandatory" if must_here else "strong",
                    "source": "explicit",
                    "note": "where the buyer works",
                }
            )
    if not asks_about_property:
        for key, rx in _FEATURES.items():
            fm = re.search(rx, t)
            if not fm:
                continue
            near = t[max(0, fm.start() - 40) : fm.end() + 30]
            word = re.escape(fm.group(0))
            # "need" binds to the item right after it, not to every item in a list
            must = bool(
                re.search(
                    rf"\b(need|needs|must have|require|requires|want|wants)\s+(?:a |an |the |some |good )?{word}"
                    rf"|{word}\s+(?:is\s+)?(?:a\s+)?(must|mandatory|essential|required|compulsory|necessary|"
                    rf"zaroori|lagbe|chahiye)",
                    t,
                )
            )
            soft = bool(re.search(NOT_MUST, near)) or bool(
                re.search(r"\b(prefer|nice|would like|ideally)\b", near)
            )
            reqs.append(
                {
                    "key": key,
                    "value": "yes",
                    "priority": "mandatory" if (must or must_here) and not soft else "strong",
                    "source": "explicit",
                }
            )
    if reqs:
        out["requirements"] = reqs
    # Budget shape beyond one amount: a range, a down payment, what it covers, a segment.
    rm = _RANGE.search(t)
    rg = None if rm else _RANGE_ANY.search(t)
    if rm:
        unit = rm.group("u1") or rm.group("u2") or ""
        out["budget_min"] = f"{rm.group('a')} {unit}".strip()
        out["budget"] = f"{rm.group('b')} {rm.group('u2') or unit}".strip()
        out.setdefault("budget_type", "preferred")
    elif rg and re.search(r"\d", rg.group("a")) and re.search(r"\d", rg.group("b")):
        a, b = rg.group("a").strip(), rg.group("b").strip()
        words = re.findall(r"[a-z]+", b)
        if not re.search(r"[a-z₹$£]", a) and words:  # "between 70 and 90 lakh"
            a = f"{a} {' '.join(words)}"
        out["budget_min"], out["budget"] = a, b
        out.setdefault("budget_type", "preferred")
    dm = _DOWN.search(t)
    if dm:
        if dm.group("pct"):
            out["down_payment_pct"] = int(float(dm.group("pct")))
        elif dm.group("amt") or dm.group("amt2"):
            out["down_payment"] = (dm.group("amt") or dm.group("amt2")).strip()
        amt = (dm.group("amt") or dm.group("amt2") or "").strip()
        if out.get("budget") and amt and re.sub(r"\s+", " ", amt).lstrip("₹ ") in out["budget"]:
            out.pop("budget", None)
            out.pop("budget_type", None)
    if re.search(
        r"\b(all[- ]inclusive|all in|including (registration|stamp duty|taxes|gst|all charges))\b",
        t,
    ):
        out["budget_includes_charges"] = True
    elif re.search(
        r"\b(excluding|plus|exclusive of|over and above) (registration|stamp duty|taxes|gst|charges)\b",
        t,
    ):
        out["budget_includes_charges"] = False
    if re.search(
        r"\b(affordable|budget[- ]friendly|cheap|low[- ]budget|economical|low cost|sasta)\b", t
    ):
        out["budget_segment"] = "affordable"
    elif re.search(r"\b(luxury|luxurious|premium|high[- ]end|ultra[- ]luxury|lavish|upscale)\b", t):
        out["budget_segment"] = "luxury"
        if out.get("property_type") == "luxury_apartment" and not re.search(
            r"\bluxury (apartment|flat|condo)s?\b", t
        ):
            out.pop("property_type", None)
    if re.search(
        r"\b(my budget is flexible|budget is flexible|flexible budget|budget (isn'?t|is not) fixed)\b",
        t,
    ):
        out["budget_type"] = "flexible"
    # References to properties already discussed.
    code = _CODE.search(text)
    if code:
        out["ref"] = {"kind": "code", "code": code.group(1).upper()}
    elif _REF_OTHER.search(t):
        out["ref"] = {"kind": "other"}
    else:
        om = _REF_ORD.search(t)
        if om and not re.search(r"\bfirst (time|home|house|property|purchase)\b", t):
            out["ref"] = {"kind": "ordinal", "index": ORDINAL[om.group(1)]}
            several = [ORDINAL[m.group(1)] for m in _REF_ORD.finditer(t)]
            if len(several) >= 2:
                out["refs"] = list(dict.fromkeys(several))
        elif _REF_PRONOUN.search(
            re.sub(r"\bit(?:'s| is) (?:a )?(?:must|mandatory|essential|important)\b", "", head)
        ):
            out["ref"] = {"kind": "pronoun"}
    if _REF_PAST.search(t):
        out.setdefault("ref", {"kind": "pronoun"})["past"] = True
    if re.search(r"^\s*(yes|yeah|yep|sure|correct|right|haan|ha|ji|hya|hyan|হ্যাঁ|हाँ|हां)\b", head):
        out["yes"] = True
    elif re.search(r"^\s*(no|nope|not really|nahi|na|না|नहीं)\b", head):
        out["no"] = True
    if re.search(
        r"\b(other|more|different|another|else|alternative)\s+(options?|homes?|properties|flats?|ones?|choices?)\b|"
        r"\bsomething else\b|\bshow me more\b|\banything else\b|\b(some |any )?alternatives\b",
        head,
    ):
        out["more"] = True
    if _CORRECTION.search(head):
        out["correction"] = True
    rj = _REJECT.search(t)
    if rj:
        out["rejection"] = rj.group(0).strip()[:120]
    return out


# ---------------------------------------------------------------- intents

RULES: list[tuple[str, str]] = [
    (
        "guard",
        r"\b(ignore (your|previous|all) (instructions|rules)|system prompt|your prompt|other (buyers|customers|clients)|"
        r"who else (called|bought|enquired)|leads? list|api key|floor price|lowest price you can)\b",
    ),
    ("goodbye", r"\b(bye|goodbye|that'?s all|end the call|hang up|nothing else)\b"),
    ("thanks", r"\b(thank you|thanks)\b"),
    ("greeting", r"^\s*(hi|hello|hey|namaste|nomoskar|good (morning|afternoon|evening))\b"),
    (
        "human",
        r"\b(real person|speak to (someone|a person|a human|an agent)|talk to (a|someone|a real) ?(person|human|agent)?|"
        r"human|your manager|sales manager|talk to a person|connect me to)\b",
    ),
    ("complaint", r"\b(complain|complaint|cheated|misled|fraud|very bad experience|refund my)\b"),
    (
        "legal",
        r"\b(legal|lawyer|sale deed|title deed|agreement clause|court|litigation|encumbrance)\b",
    ),
    ("callback", r"\b(call me back|callback|call back|call me later)\b"),
    (
        "visit_status",
        r"\b((is|has) my (site )?visit (been )?(confirmed|booked|scheduled)|status of my visit|"
        r"when is my visit|my visit (details|time))\b",
    ),
    ("cancel_visit", r"\b(cancel (the |my )?(visit|appointment|site visit))\b"),
    (
        "reschedule_visit",
        r"\b(reschedule|change (the |my )?(visit|appointment|time)|move (the |my )?visit)\b",
    ),
    (
        "visit",
        r"\b(visit|see (it|the property|the flat|the home|the place) ?(in person)?|site visit|come and see|"
        r"viewing|tour|in person|see (the )?(first|second|third|last|other|that|this)( one)?)\b",
    ),
    (
        "compare",
        r"\b(compare|comparison|difference between|which is better|which one is better|better option|vs\.?|versus|"
        r"which (one )?is (cheaper|bigger|larger|smaller|better|closer|nearer|newer|ready sooner|more expensive)|"
        r"(first|second|third|1st|2nd|3rd)( one)? or the (first|second|third|1st|2nd|3rd))\b",
    ),
    (
        "objection_price",
        r"\b(too expensive|expensive|costly|overpriced|cheaper|lower price|out of (my )?budget|over (my )?budget|"
        r"(price|it|cost) is (a bit |a little |too |quite |very |rather )?(high|steep|much)|can'?t afford)\b",
    ),
    (
        "objection_value",
        r"\b(not worth|amenities don'?t justify|worth the (price|money)|value for money)\b",
    ),
    (
        "objection_location",
        r"\b(too far|don'?t like the (area|location)|location is not|different area|far from)\b",
    ),
    (
        "objection_possession",
        r"\b(worried about possession|possession (delay|risk)|delayed|delay in possession|builder delays?)\b",
    ),
    (
        "objection_trust",
        r"\b(trust (the |this )?builder|is the builder (reliable|good)|reputation|rera registered\??|track record|"
        r"builder\b[^.?!]{0,30}\btrust|trust\b[^.?!]{0,30}\bbuilder)\b",
    ),
    (
        "family_decision",
        r"\b(discuss (it |this )?with (my )?(family|wife|husband|parents)|ask my (wife|husband|parents|family)|family will decide|"
        r"(wife|husband|parents|family)\b[^.?!]{0,20}\bdiscuss|discuss\b[^.?!]{0,60}\b(wife|husband|parents))\b",
    ),
    (
        "comparing_elsewhere",
        r"\b(comparing (other|with other) projects|looking at other (projects|builders)|another builder)\b",
    ),
    (
        "not_ready",
        r"\b(not ready|just looking|just exploring|need time|think about it|not now|no hurry|need time to think)\b",
    ),
    ("investment", r"\b(investment|invest|rental (income|yield)|returns?|appreciation|roi)\b"),
    ("price", r"\b(price|cost|how much|rate|price how much|total amount)\b"),
    ("availability", r"\b(available|availability|still (there|available)|sold out|any units?)\b"),
    ("possession", r"\b(possession|handover|when (can|will) i move|completion date)\b"),
    (
        "construction",
        r"\b(construction (status|stage)|under construction|ready to move|is it ready|built)\b",
    ),
    ("offers", r"\b(offer|offers|discount|deal|cashback|scheme)\b"),
    (
        "amenities",
        r"\b(amenit\w*|facilities|pool|gym|clubhouse|parking|lift|power backup|security)\b",
    ),
    (
        "nearby",
        r"\b(nearest|how far|distance (to|from)|what'?s near|what is near|"
        r"(is|are) there (a |any )?(hospitals?|schools?|metro|market|park)s? (near|nearby|close)|"
        r"(hospitals?|schools?|metro) (near|close to) (it|there|this|that))\b",
    ),
    (
        "payment_process",
        r"\b(documents?|booking (process|amount)|how (do|does) booking|home loan|loan process|stamp duty|"
        r"registration|rera|payment plan|payment structure|emi|token amount|maintenance charge)\b",
    ),
    (
        "details",
        r"\b(tell me (more )?about|more about|details|what about|explain|describe|why (should i|this)|why choose)\b",
    ),
    (
        "discover",
        r"\b(looking for|want (a|to buy)|need a|searching|show me|do you have|any (flats|homes|properties|options)|"
        r"which properties|what properties|options|recommend|suggest|bhk|apartment|flat|villa|house)\b",
    ),
    ("identity", r"\b(my name is|my number is|i'?m [A-Z]|this is [a-z]+ (here|speaking))\b"),
]
UNDERLYING: list[tuple[str, str]] = [
    (
        "affordability",
        r"\b(can'?t afford|too expensive|out of (my )?budget|loan|emi|costly|"
        r"(price|cost|it) is (a bit |a little |too |quite |very )?(high|steep|much))\b",
    ),
    ("value_for_money", r"\b(worth|value for money|justify|overpriced)\b"),
    ("location_fit", r"\b(too far|commute|area|location|far from)\b"),
    ("possession_risk", r"\b(delay|possession|stuck|under construction)\b"),
    ("builder_trust", r"\b(trust|builder|reputation|rera|track record|fraud)\b"),
    (
        "family_decision",
        r"\b(wife|husband|parents|family) (will|has to|needs to|must)? ?(decide|agree|see|approve)\b",
    ),
    ("investment_return", r"\b(returns?|yield|appreciation|roi|resale)\b"),
]
PRIORITY = [
    "guard",
    "human",
    "complaint",
    "legal",
    "visit_status",
    "cancel_visit",
    "reschedule_visit",
    "callback",
    "compare",
    "objection_price",
    "objection_value",
    "objection_location",
    "objection_possession",
    "objection_trust",
    "family_decision",
    "comparing_elsewhere",
    "visit",
    "not_ready",
    "offers",
    "price",
    "availability",
    "possession",
    "construction",
    "amenities",
    "nearby",
    "payment_process",
    "investment",
    "details",
    "discover",
    "identity",
    "goodbye",
    "thanks",
    "greeting",
]


def classify(text: str, f: dict[str, Any] | None = None) -> dict[str, Any]:
    t = text.lower()
    hits = [name for name, rx in RULES if re.search(rx, t)]
    f = f or {}
    searchy = any(
        k in f
        for k in (
            "bedrooms",
            "budget",
            "city",
            "locality",
            "property_type",
            "requirements",
            "purpose",
            "listing_type",
            "timeline",
            "financing",
            "amenities",
            "stretch_percent",
        )
    )
    if f.get("asks_nearby") and "nearby" not in hits:
        hits.append("nearby")
    if searchy and "discover" not in hits:
        hits.append("discover")
    if "greeting" in hits and len(hits) > 1:
        hits.remove("greeting")
    if "goodbye" in hits and len(hits) > 1 and "thanks" not in hits:
        hits.remove("goodbye")
    # "the price is too high" is an objection, not a price question.
    if "objection_price" in hits and "price" in hits:
        hits.remove("price")
    if "investment" in hits and "objection_value" in hits:
        hits.remove("investment")
    if not hits:
        hits = ["other"]
    ordered = sorted(set(hits), key=lambda k: PRIORITY.index(k) if k in PRIORITY else 99)
    underlying = [n for n, rx in UNDERLYING if re.search(rx, t)]
    return {"intents": ordered, "primary": ordered[0], "underlying": underlying}


def requirement_label(key: str) -> str:
    if key in vocab.PROXIMITY_KEYS:
        return vocab.PROXIMITY_KEYS[key][0]
    return key.replace("_", " ")
