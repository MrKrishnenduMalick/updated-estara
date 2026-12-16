# ruff: noqa: E501
"""Hybrid retrieval with evidence validation: the knowledge side of Tara's answers.

Pipeline for one question:
1. Context-aware rewriting: a follow-up ("what about that for the first one?") borrows the
   property in focus and the previous question's subject from the call context.
2. Decomposition: a multi-part question becomes sub-questions, each answered (or not) alone.
3. Multi-query: each sub-question is searched as written, keyword-only and synonym-expanded.
4. Retrieval: BM25 over stored term counts, plus vector search over LSA embeddings
   (pgvector when installed), both restricted by metadata (verified, not archived, company-wide
   or about this property/project/city).
5. Fusion (reciprocal rank) and reranking (query coverage, phrase match, section match,
   metadata boost, freshness).
6. Evidence checks: coverage threshold, duplicate removal, contradiction detection across
   documents, freshness warnings, a confidence score.
7. Fail closed: below the confidence threshold, or on a contradiction, nothing is returned as
   fact; the result says what could not be verified. Every decision is logged
   (evidence_records).

Prices, availability, possession and construction never come from documents: those questions
are flagged as dynamic and answered from the property tables."""

from __future__ import annotations

import math
import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from typing import Any

import numpy as np
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.knowledge import service as kb
from app.models import EvidenceRecord, KnowledgeChunk, KnowledgeDocument, Property
from app.rag import embeddings

RRF_K = 60
CONFIDENCE_MIN = 0.45
DUPLICATE_SIM = 0.85
_SPLIT = re.compile(
    r"\?\s+(?=\w)|\s+(?:and also|also|and what about|what about|and how about|plus)\s+|;\s*"
    r"|,?\s+and\s+(?=(?:how|what|when|where|who|which|can|is|are|do|does|will)\b)",
    re.I,
)
OOV_MAX = 0.5  # withhold when MORE than this share of key terms is unknown to the documents
COVERAGE_MIN = 0.6  # share of the question a passage must cover to count as evidence
# Hindi/Bengali in Latin letters: grammar words that carry no topic.
ROMAN_FILLER = {
    "ke",
    "ki",
    "ka",
    "liye",
    "lie",
    "kaunse",
    "kaunsa",
    "kaun",
    "kya",
    "hai",
    "hain",
    "mujhe",
    "chahiye",
    "se",
    "me",
    "mein",
    "ko",
    "aur",
    "ya",
    "bhi",
    "toh",
    "to",
    "hota",
    "hoti",
    "kaise",
    "kab",
    "kitna",
    "kitni",
    "kitne",
    "milega",
    "milegi",
    "karna",
    "karo",
    "hoga",
    "ek",
    "sawal",
    "ar",
    "er",
    "te",
    "kon",
    "kono",
    "lagbe",
    "ache",
    "achhe",
    "amar",
    "ami",
    "kore",
    "koto",
    "dorkar",
    "jonno",
    "bolun",
    "bolo",
}
# Verbs and fillers that never identify a topic ("how do refunds work").
GENERIC = {
    "work",
    "works",
    "working",
    "happen",
    "happens",
    "take",
    "takes",
    "get",
    "need",
    "needed",
    "long",
    "much",
    "many",
    "way",
    "tell",
    "know",
    "explain",
    "please",
    "want",
    "like",
    "could",
    "would",
    "should",
    "ok",
    "okay",
    "help",
    "offer",
    "give",
    "provide",
    "about",
    "keep",
    "keeping",
    "bring",
    "have",
    "let",
}
# Listing words and places belong to the property, not to policy documents.
LISTING_WORDS = {
    "flat",
    "apartment",
    "home",
    "house",
    "property",
    "unit",
    "bhk",
    "villa",
    "project",
    "first",
    "second",
    "third",
    "one",
}
_FOLLOW = re.compile(r"\b(that|it|this|same|them|those)\b", re.I)


@dataclass
class Hit:
    chunk: KnowledgeChunk
    doc: KnowledgeDocument
    lexical: float = 0.0
    vector: float = 0.0
    fused: float = 0.0
    coverage: float = 0.0
    score: float = 0.0
    reasons: list[str] = field(default_factory=list)


def decompose(question: str) -> list[str]:
    parts = [p.strip(" ?.,") for p in _SPLIT.split(question) if p and p.strip(" ?.,")]
    return [p for p in parts if len(kb.tokens(p)) >= 1][:4] or [question]


def variants(q: str) -> list[str]:
    content, expanded = kb.rewrite(q)
    out = [q]
    if content:
        out.append(" ".join(content))
    if expanded and set(expanded) != set(content):
        out.append(" ".join(expanded))
    return list(dict.fromkeys(out))


async def _candidates(
    db: AsyncSession, prop: Property | None
) -> list[tuple[KnowledgeChunk, KnowledgeDocument]]:
    q = (
        select(KnowledgeChunk, KnowledgeDocument)
        .join(KnowledgeDocument, KnowledgeDocument.id == KnowledgeChunk.document_id)
        .where(KnowledgeDocument.archived.is_(False), KnowledgeDocument.status == "verified")
    )
    if prop is not None:
        q = q.where(
            (KnowledgeDocument.property_id.is_(None)) | (KnowledgeDocument.property_id == prop.id)
        )
        q = q.where(
            (KnowledgeDocument.project_id.is_(None))
            | (KnowledgeDocument.project_id == prop.project_id)
        )
    return list((await db.execute(q.limit(5000))).all())


def _bm25(query: str, rows: list[tuple[KnowledgeChunk, KnowledgeDocument]]) -> dict[Any, float]:
    content, expanded = kb.rewrite(query)
    if not content or not rows:
        return {}
    n = len(rows)
    avg = sum(c.length for c, _ in rows) / n or 1
    df: Counter[str] = Counter()
    for c, _ in rows:
        df.update(set(c.terms))
    out = {}
    for c, _d in rows:
        tf, s = c.terms, 0.0
        for t in expanded:
            m = kb._match(t, tf)
            if m is None:
                continue
            f = tf[m]
            idf = math.log(1 + (n - df[m] + 0.5) / (df[m] + 0.5))
            w = 1.0 if t in content else 0.6
            s += w * idf * f * (kb.K1 + 1) / (f + kb.K1 * (1 - kb.B + kb.B * c.length / avg))
        if s > 0:
            out[c.id] = s
    return out


async def _vector(
    db: AsyncSession,
    query: str,
    rows: list[tuple[KnowledgeChunk, KnowledgeDocument]],
    top: int = 20,
) -> dict[Any, float]:
    model = await embeddings.current(db)
    if model is None or not rows:
        return {}
    qv = model.embed(query)
    if not np.any(qv):
        return {}
    ids = {c.id for c, _ in rows}
    if await embeddings.has_vector_column(db):
        res = (
            await db.execute(
                text(
                    "SELECT id, 1 - (embedding <=> CAST(:v AS vector)) AS sim FROM knowledge_chunks "
                    "WHERE embedding IS NOT NULL ORDER BY embedding <=> CAST(:v AS vector) LIMIT :k"
                ),
                {"v": str([round(float(x), 6) for x in qv]), "k": top * 4},
            )
        ).all()
        return {r.id: float(r.sim) for r in res if r.id in ids and r.sim > 0}
    sims = {}
    for c, _ in rows:
        if c.embedding_json:
            sims[c.id] = float(np.dot(qv, np.asarray(c.embedding_json, dtype=np.float32)))
    return dict(sorted(((k, v) for k, v in sims.items() if v > 0), key=lambda kv: -kv[1])[:top])


def _rrf(rankings: list[dict[Any, float]]) -> dict[Any, float]:
    fused: dict[Any, float] = defaultdict(float)
    for r in rankings:
        for rank, (cid, _s) in enumerate(sorted(r.items(), key=lambda kv: -kv[1])):
            fused[cid] += 1.0 / (RRF_K + rank + 1)
    return fused


def _coverage(
    question: str, chunk: KnowledgeChunk, ignore: set[str] | frozenset = frozenset()
) -> float:
    content, _ = kb.rewrite(question)
    content = [t for t in content if t not in ignore] or content
    if not content:
        return 0.0
    hit = sum(
        1
        for t in content
        if kb._match(t, chunk.terms) or any(kb._match(x, chunk.terms) for x in kb._syns(t))
    )
    return hit / len(content)


_NUM = re.compile(
    r"(?P<cur>₹|rs\.?|inr|aed|£|\$)?\s*(?P<n>\d[\d,]*(?:\.\d+)?)\s*"
    r"-?\s*(?P<unit>%|percent|lakh|crore|days?|months?|years?|hours?|hrs?|k|kw)?",
    re.I,
)
_NEG = re.compile(r"\b(not|no|never|cannot|can't|isn't|aren't|won't)\b", re.I)


def _figures(text_: str) -> dict[str, set[str]]:
    """Figures by kind: percent, money, duration, power. Plain numbers are not compared."""
    out: dict[str, set[str]] = defaultdict(set)
    for m in _NUM.finditer(text_):
        unit = (m.group("unit") or "").lower()
        n = m.group("n").replace(",", "")
        if unit in ("%", "percent"):
            out["percent"].add(n)
        elif m.group("cur") or unit in ("lakh", "crore", "k"):
            out["money"].add(n + unit)
        elif unit.startswith(("day", "month", "year", "hour", "hr")):
            out["duration"].add(n + unit[:1])
        elif unit == "kw":
            out["power"].add(n)
    for m in re.finditer(r"\b(\d{1,2})\s*(am|pm)\b", text_, re.I):
        out["time"].add(m.group(1) + m.group(2).lower())
    return out


def contradictions(
    hits: list[Hit], ignore: set[str] | frozenset = frozenset()
) -> list[dict[str, Any]]:
    """Two verified documents answering the same question with a different figure of the same
    kind (a different percentage, amount or period), or one saying yes and one no, contradict
    each other: neither is stated as fact."""
    out = []
    seen: set[tuple[Any, Any]] = set()
    # Every pair of passages from different documents: a document's best passage may be on
    # another section ("Booking process") while its "Token amount" passage clashes.
    for i in range(len(hits)):
        for j in range(i + 1, len(hits)):
            a, b = hits[i], hits[j]
            pair = tuple(sorted((str(a.doc.id), str(b.doc.id))))
            if a.doc.id == b.doc.id or pair in seen:
                continue
            if any(h.chunk.section and h.chunk.section == h.doc.title for h in (a, b)):
                continue  # a document's preamble (its banner and title) answers nothing
            if min(a.coverage, b.coverage) < COVERAGE_MIN:
                continue
            same_section = bool(
                a.chunk.section
                and b.chunk.section
                and (set(kb.tokens(a.chunk.section)) & set(kb.tokens(b.chunk.section)))
            )
            similar = (
                kb._cos(kb.trigrams(a.chunk.text[:600]), kb.trigrams(b.chunk.text[:600])) > 0.5
            )
            if not (same_section or similar):
                continue
            fa, fb = _figures(a.chunk.text), _figures(b.chunk.text)
            clash = [k for k in fa if k in fb and not (fa[k] & fb[k])]
            if (
                clash
                or bool(_NEG.search(a.chunk.text)) != bool(_NEG.search(b.chunk.text))
                and similar
                and same_section
            ):
                seen.add(pair)
                out.append(
                    {
                        "documents": [a.doc.title, b.doc.title],
                        "figures": {k: [sorted(fa[k]), sorted(fb[k])] for k in clash},
                    }
                )
    return out


def _key_term(question: str, df: Counter[str], ignore: set[str] | frozenset) -> list[str] | None:
    """The question's two most distinctive terms the documents know (lowest document
    frequency). A passage must contain one of them to count as evidence."""
    content, _ = kb.rewrite(question)
    known = sorted(
        {t for t in content if t not in ignore and df.get(t, 0) > 0}, key=lambda t: (df[t], t)
    )
    return known[:2] or None


def _has(chunk: KnowledgeChunk, term: str) -> bool:
    return kb._match(term, chunk.terms) is not None or any(
        kb._match(x, chunk.terms) for x in kb._syns(term)
    )


def _dedupe(hits: list[Hit]) -> list[Hit]:
    kept: list[Hit] = []
    for h in hits:
        g = kb.trigrams(h.chunk.text[:800])
        if any(
            kb._cos(g, kb.trigrams(k.chunk.text[:800])) > DUPLICATE_SIM
            and _figures(h.chunk.text) == _figures(k.chunk.text)
            for k in kept
        ):
            h.reasons.append("duplicate of a higher-ranked passage")
            continue
        kept.append(h)
    return kept


async def answer(
    db: AsyncSession,
    question: str,
    *,
    prop: Property | None = None,
    city: str | None = None,
    context: dict[str, Any] | None = None,
    call_id: str | None = None,
    limit: int = 3,
) -> dict[str, Any]:
    context = context or {}
    q = question.strip()
    from app.engine import language as L

    lang = L.detect(q)
    if lang in ("hinglish", "banglish"):
        # Drop Hinglish/Banglish function words ("ke liye", "kaunse"), keep content and glosses.
        filler = ROMAN_FILLER | (L.HINGLISH - {"ghar", "flat", "booking", "documents"})
        kept = [w for w in re.findall(r"[\w']+", q) if w.lower() not in filler]
        q_search = " ".join(kept + list(L.gloss(q)))
    elif lang in ("hi", "bn"):
        q_search = f"{q} {' '.join(L.gloss(q))}"
    else:
        q_search = q
    rewritten = q_search
    # Context-aware: a follow-up borrows the subject of the previous question.
    if len(kb.tokens(q)) <= 4 and _FOLLOW.search(q) and context.get("last_question"):
        rewritten = f"{context['last_question']} {q}"
    topics = kb.dynamic_topics(q)
    base: dict[str, Any] = {
        "question": q,
        "rewritten": rewritten if rewritten != q else None,
        "dynamic_topics": topics,
    }
    if prop is not None:
        base["authoritative_property_facts"] = kb._property_facts(prop)
    about_a_home = prop is not None or re.search(
        r"\b(first|second|third|this|that|the) (one|flat|home|property|unit|apartment)\b|\bit\b",
        q,
        re.I,
    )
    # Only a request for the live value is dynamic ("when is possession for it?"), not a
    # policy question that mentions the topic ("what happens if possession is delayed?").
    if "offers" in topics and not re.search(
        r"\b(discount|deal|cashback|scheme|offers? on|any offers?)\b", q, re.I
    ):
        topics = [t for t in topics if t != "offers"]
    asks_value = {
        "price": r"\b(price|cost|how much|rate)\b",
        "availability": r"\b(available|availability|sold|left|any units?)\b",
        "possession": r"\b(when|date|by when|how soon|possession (date|time))\b",
        "construction": r"\b(status|stage|progress|complete|completed|ready|is it built)\b",
        "offers": r"\b(discount|deal|cashback|scheme|offers?)\b",
    }
    policy = re.search(
        r"\b(policy|happens if|what if|delay|delayed|compensation|process|plans?|"
        r"rules?|resell|resale|gst|tax|tds|charged)\b",
        q,
        re.I,
    )
    topics = [t for t in topics if re.search(asks_value.get(t, r"$^"), q, re.I)]
    if topics and about_a_home and not policy:
        # Price, availability, possession and offers on a home come from the property records.
        return await _log(
            db,
            call_id,
            q,
            base
            | {
                "status": "not_found",
                "confidence": 0.0,
                "use_property_records": True,
                "reason": f"{', '.join(topics)} for a specific home comes from the property records, "
                "not from documents",
            },
            "withheld",
            0.0,
            [],
        )
    rows = await _candidates(db, prop)
    ignore = LISTING_WORDS | ROMAN_FILLER | GENERIC | await _places(db)
    if rows:
        # Out-of-scope check: key terms that appear nowhere in the verified documents.
        vocab: set[str] = set()
        for c, _d in rows:
            vocab.update(c.terms)
        content, _ = kb.rewrite(rewritten)
        content = [t for t in content if t not in ignore]
        unknown = [
            t
            for t in content
            if kb._match(t, dict.fromkeys(vocab, 1)) is None
            and not any(kb._match(x, dict.fromkeys(vocab, 1)) for x in kb._syns(t))
        ]
        if content and len(unknown) / len(content) > OOV_MAX:
            return await _log(
                db,
                call_id,
                q,
                base
                | {
                    "status": "not_found",
                    "confidence": 0.0,
                    "reason": "our verified documents don't cover " + ", ".join(unknown[:5]),
                },
                "withheld",
                0.0,
                [],
            )
    if not rows:
        return await _log(
            db,
            call_id,
            q,
            base | {"status": "not_found", "reason": "no verified documents to search"},
            "withheld",
            0.0,
            [],
        )
    df_all: Counter[str] = Counter()
    for c, _d in rows:
        df_all.update(set(c.terms))
    # "...policy for the moon base": a place or subject our documents and listings don't know.
    tail = re.search(
        r"\b(?:for|in|at|on)\s+(?:the\s+|a\s+|my\s+)?([a-z]+(?:\s+[a-z]+){0,2})\s*\??\s*$",
        rewritten.lower(),
    )
    if tail:
        words = [kb.stem(w) for w in kb.tokens(tail.group(1))]
        if words and any(df_all.get(w, 0) == 0 and w not in ignore for w in words):
            return await _log(
                db,
                call_id,
                q,
                base
                | {
                    "status": "not_found",
                    "confidence": 0.0,
                    "reason": f"our verified documents say nothing about '{tail.group(1)}'",
                },
                "withheld",
                0.0,
                [],
            )
    by_id = {c.id: (c, d) for c, d in rows}
    city = city or (prop.city if prop else None)
    parts = decompose(rewritten)
    results = []
    all_hits: list[Hit] = []
    for part in parts:
        rankings = []
        for v in variants(part):
            rankings.append(_bm25(v, rows))
            rankings.append(await _vector(db, v, rows))
        fused = _rrf([r for r in rankings if r])
        hits = []
        lex = rankings[0] if rankings else {}
        top_lex = max(lex.values(), default=0) or 1
        for cid, fscore in sorted(fused.items(), key=lambda kv: -kv[1])[:20]:
            c, d = by_id[cid]
            h = Hit(c, d, lexical=lex.get(cid, 0.0) / top_lex, fused=fscore)
            h.coverage = _coverage(part, c, ignore)
            boost = 0.0
            if prop is not None and d.property_id == prop.id:
                boost += 0.3
                h.reasons.append("about this property")
            if prop is not None and prop.project_id and d.project_id == prop.project_id:
                boost += 0.2
            if city and d.city and d.city.lower() == city.lower():
                boost += 0.1
            phrase = " ".join(kb.rewrite(part)[0][:3])
            if phrase and phrase in " ".join(kb.tokens(c.text)):
                boost += 0.1
                h.reasons.append("phrase match")
            if c.section and any(t in c.section.lower() for t in kb.rewrite(part)[0]):
                boost += 0.1
                h.reasons.append("section heading matches")
            fresh = kb.freshness(d, prop)
            h.score = (fscore * RRF_K) * (0.5 + h.coverage) + boost - (0.2 if fresh else 0)
            hits.append(h)
        hits.sort(key=lambda h: -h.score)
        key = _key_term(part, df_all, ignore)
        valid = [
            h
            for h in hits
            if h.coverage >= COVERAGE_MIN
            and (h.lexical > 0 or h.fused > 0)
            and (key is None or any(_has(h.chunk, k) for k in key))
        ]
        conflict = contradictions(valid[:6], ignore)  # before de-duplication: a contradiction
        valid = _dedupe(valid)  # looks like a near-duplicate
        best = valid[0] if valid else None
        margin = (best.score - valid[1].score) if len(valid) > 1 else (best.score if best else 0)
        conf = 0.0
        if best:
            conf = min(
                1.0,
                0.55 * best.coverage + 0.25 * min(1.0, best.lexical) + 0.2 * min(1.0, margin + 0.3),
            )
        decision = (
            "conflict"
            if conflict
            else "answered"
            if best and conf >= CONFIDENCE_MIN
            else "withheld"
        )
        results.append(
            {
                "question": part,
                "decision": decision,
                "confidence": round(conf, 2),
                "passages": [_passage(h, prop) for h in valid[:limit]]
                if decision == "answered"
                else [],
                **({"conflict": conflict} if conflict else {}),
                **(
                    {
                        "reason": "no verified passage covers this part"
                        if not best
                        else "evidence too weak to state as fact"
                    }
                    if decision == "withheld"
                    else {}
                ),
            }
        )
        all_hits += valid[:limit]
    answered = [r for r in results if r["decision"] == "answered"]
    status = (
        "verified"
        if answered and len(answered) == len(results)
        else "partial"
        if answered
        else "conflict"
        if any(r["decision"] == "conflict" for r in results)
        else "not_found"
    )
    out = base | {
        "status": status,
        "parts": results,
        "passages": [p for r in answered for p in r["passages"]][: limit * 2],
        "confidence": round(min((r["confidence"] for r in results), default=0.0), 2),
        "retrieval": {
            "lexical": "BM25",
            "vector": "pgvector cosine"
            if await embeddings.has_vector_column(db)
            else "cosine in Python",
            "fusion": f"reciprocal rank (k={RRF_K})",
            "embedding_model": embeddings.MODEL_NAME,
        },
    }
    if status != "verified":
        out["reason"] = "; ".join(
            f"'{r['question']}': {r.get('reason') or 'documents disagree'}"
            for r in results
            if r["decision"] != "answered"
        )
    return await _log(
        db,
        call_id,
        q,
        out,
        {"verified": "answered", "partial": "partial", "conflict": "conflict"}.get(
            status, "withheld"
        ),
        out["confidence"],
        out["passages"],
    )


_place_words: set[str] | None = None


async def _places(db: AsyncSession) -> set[str]:
    """Words of city and locality names (stemmed), to ignore in the out-of-scope check."""
    global _place_words
    if _place_words is None:
        from app.models import Property as P

        names = (await db.execute(select(P.city, P.locality).distinct())).all()
        _place_words = {kb.stem(w) for c, loc in names for w in kb.tokens(f"{c} {loc or ''}")}
    return _place_words


def _passage(h: Hit, prop: Property | None) -> dict[str, Any]:
    return {
        "text": h.chunk.text[:700],
        "document": h.doc.title,
        "document_id": str(h.doc.id),
        "doc_type": h.doc.doc_type,
        "version": h.doc.version,
        "section": h.chunk.section,
        "page": h.chunk.page,
        "verification": h.doc.status,
        "verified_at": h.doc.verified_at.isoformat() if h.doc.verified_at else None,
        "relevance": round(h.score, 3),
        "coverage": round(h.coverage, 2),
        "freshness_warnings": kb.freshness(h.doc, prop),
        "why": h.reasons[:3],
    }


async def _log(
    db: AsyncSession,
    call_id: str | None,
    q: str,
    out: dict[str, Any],
    decision: str,
    confidence: float,
    passages: list[dict[str, Any]],
) -> dict[str, Any]:
    db.add(
        EvidenceRecord(
            vapi_call_id=call_id,
            question=q[:2000],
            decision=decision[:16],
            confidence=float(confidence),
            passages=[
                {k: p.get(k) for k in ("document", "section", "page", "coverage", "relevance")}
                for p in passages
            ][:6],
            problems=[out["reason"]] if out.get("reason") else [],
        )
    )
    return out
