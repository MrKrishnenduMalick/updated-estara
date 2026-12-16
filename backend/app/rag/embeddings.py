"""Embeddings for vector retrieval, trained on the knowledge corpus itself.

The default model is latent semantic analysis (LSA): TF-IDF over word stems and stem bigrams,
reduced with a truncated SVD to at most 256 dimensions. It needs no downloaded model and no
external service: it is retrained from the verified chunks whenever knowledge changes, and is
stored in rag_models. It captures co-occurrence ("token amount" ~ "booking amount" when the
corpus uses both in similar passages); it is weaker than a pretrained neural encoder on words
the corpus never contains. `Embedder` is the seam for swapping in a pretrained model.

Vectors are written to knowledge_chunks.embedding (pgvector, cosine index) when the extension is
installed, and always to knowledge_chunks.embedding_json, so retrieval works either way."""

from __future__ import annotations

import math
import uuid
from collections import Counter
from typing import Any

import numpy as np
from sqlalchemy import select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.knowledge.service import stem, tokens
from app.models import KnowledgeChunk, KnowledgeDocument, RagModel

DIMS = 256
MODEL_NAME = "lsa-tfidf-svd-v1"
_cache: dict[str, Any] = {}
_vector_column: bool | None = None


def features(text_: str) -> Counter[str]:
    stems = [stem(t) for t in tokens(text_)]
    feats = Counter(stems)
    feats.update(f"{a}_{b}" for a, b in zip(stems, stems[1:], strict=False))
    return feats


class Embedder:
    """vocabulary: feature -> (column, idf); components: features x dims (float32)."""

    def __init__(self, vocabulary: dict[str, list[float]], components: np.ndarray) -> None:
        self.vocab = vocabulary
        self.components = components
        self.dims = components.shape[1]

    def embed(self, text_: str) -> np.ndarray:
        v = np.zeros(len(self.vocab), dtype=np.float32)
        for f, n in features(text_).items():
            hit = self.vocab.get(f)
            if hit:
                v[int(hit[0])] = (1 + math.log(n)) * hit[1]
        out = v @ self.components
        norm = float(np.linalg.norm(out))
        vec = out / norm if norm else out
        padded = np.zeros(DIMS, dtype=np.float32)
        padded[: len(vec)] = vec
        return padded


def train(texts: list[str]) -> Embedder:
    docs = [features(t) for t in texts]
    df: Counter[str] = Counter()
    for d in docs:
        df.update(d.keys())
    n = len(docs)
    # keep features seen in at least one chunk (corpus is small); cap vocabulary size
    keep = [f for f, c in df.most_common(8000)]
    vocab = {f: [i, math.log((1 + n) / (1 + df[f])) + 1.0] for i, f in enumerate(keep)}
    m = np.zeros((n, len(vocab)), dtype=np.float32)
    for r, d in enumerate(docs):
        for f, c in d.items():
            hit = vocab.get(f)
            if hit:
                m[r, hit[0]] = (1 + math.log(c)) * hit[1]
    norms = np.linalg.norm(m, axis=1, keepdims=True)
    m = m / np.where(norms == 0, 1, norms)
    k = max(1, min(DIMS, n - 1 if n > 1 else 1, len(vocab)))
    # Truncated SVD. With fewer chunks than terms, work on the chunk-by-chunk Gram matrix
    # (n x n) instead of the full matrix: same singular vectors, much faster.
    if n < len(vocab):
        evals, evecs = np.linalg.eigh(m @ m.T)
        order = np.argsort(evals)[::-1][:k]
        s = np.sqrt(np.clip(evals[order], 0, None))
        u = evecs[:, order]
        safe = np.where(s == 0, 1, s)
        comps = ((m.T @ u) / (safe**2)).astype(np.float32)
    else:
        _u, s, vt = np.linalg.svd(m, full_matrices=False)
        comps = (vt[:k].T / np.where(s[:k] == 0, 1, s[:k])).astype(np.float32)
    return Embedder(vocab, comps)


async def has_vector_column(db: AsyncSession) -> bool:
    global _vector_column
    if _vector_column is None:
        n = await db.scalar(
            text(
                "SELECT count(*) FROM information_schema.columns "
                "WHERE table_name = 'knowledge_chunks' AND column_name = 'embedding'"
            )
        )
        _vector_column = bool(n)
    return _vector_column


async def rebuild(db: AsyncSession) -> dict[str, Any]:
    """Retrain on every verified chunk and re-embed all chunks (pending ones too, so they are
    ready the moment they are verified; retrieval still only reads verified documents)."""
    rows = list(
        (
            await db.execute(
                select(KnowledgeChunk.id, KnowledgeChunk.text, KnowledgeDocument.status)
                .join(KnowledgeDocument, KnowledgeDocument.id == KnowledgeChunk.document_id)
                .where(KnowledgeDocument.archived.is_(False))
            )
        ).all()
    )
    verified = [t for _, t, st in rows if st == "verified"]
    if not verified:
        _cache.pop("model", None)
        return {"trained": False, "reason": "no verified chunks"}
    model = train(verified)
    await db.execute(update(RagModel).values(active=False))
    db.add(
        RagModel(
            id=uuid.uuid4(),
            name=MODEL_NAME,
            dims=model.dims,
            vocabulary=model.vocab,
            components=model.components.tobytes(),
            chunks=len(verified),
            active=True,
        )
    )
    vector = await has_vector_column(db)
    for cid, txt, _st in rows:
        vec = model.embed(txt)
        values = [round(float(x), 6) for x in vec]
        await db.execute(
            update(KnowledgeChunk).where(KnowledgeChunk.id == cid).values(embedding_json=values)
        )
        if vector:
            await db.execute(
                text("UPDATE knowledge_chunks SET embedding = CAST(:v AS vector) WHERE id = :id"),
                {"v": str(values), "id": cid},
            )
    await db.flush()
    _cache["model"] = model
    return {
        "trained": True,
        "model": MODEL_NAME,
        "dims": model.dims,
        "chunks": len(rows),
        "trained_on": len(verified),
        "vector_index": vector,
    }


async def current(db: AsyncSession) -> Embedder | None:
    if "model" in _cache:
        return _cache["model"]
    row = await db.scalar(
        select(RagModel)
        .where(RagModel.active.is_(True))
        .order_by(RagModel.created_at.desc())
        .limit(1)
    )
    if row is None:
        return None
    comps = np.frombuffer(row.components, dtype=np.float32).reshape(len(row.vocabulary), row.dims)
    _cache["model"] = Embedder(row.vocabulary, comps)
    return _cache["model"]


def reset_cache() -> None:
    _cache.clear()
    global _vector_column
    _vector_column = None
