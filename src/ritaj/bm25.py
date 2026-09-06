"""BM25 sparse-retrieval sidecar.

Exact-term matches (course codes, names, fee numbers) that dense embeddings blur
over need a keyword index running alongside the vector search. We keep a BM25
sidecar over the very same chunks stored in the vector store, query both, and
fuse the two rankings in retrieve.py (RRF). (Qdrant can do sparse vectors
natively too — folding BM25 into the store is a possible future simplification,
see future.md.)

There is no second copy of the corpus to keep in sync: build_index() populates
the vector store, and this module reads the chunks back out of it (vectorstore.
get_all). The index is built lazily and cached, mirroring the lazy model load in
embeddings.py — fine for a serve-after-offline-build workflow (rebuild the index,
restart the API).

Tokenization normalizes Arabic before matching (arabic.py): a literal keyword
index treats مقرر and المقرر as different words, so without this the BM25 half of
the funnel is nearly blind in Arabic. The same normalization runs on documents
(at index build) and queries (at search), so both meet in the same canonical
form. English passes through unchanged.
"""

import re
from functools import lru_cache

from rank_bm25 import BM25Okapi

from . import arabic, vectorstore

# \w+ splits on whitespace AND punctuation (so the ؟ in مقرر؟ no longer sticks),
# and matches Arabic letters/digits as word characters.
_TOKEN = re.compile(r"\w+")


def _tokenize(text: str) -> list[str]:
    text = arabic.normalize_light(text).lower()
    return [arabic.strip_article(t) for t in _TOKEN.findall(text)]


# Ceiling on the cached document-vector map (see `_Index.vectors`). 20k chunks
# of 1024 float32 is ~80 MB, which a free-tier container can hold beside two
# transformer models; beyond that the map is dropped and the grounding guardrail
# falls back to embedding what it needs. A latency optimisation must not be the
# thing that puts the service into swap.
_MAX_CACHED_VECTORS = 20_000


class _Index:
    """A BM25 index plus the id/doc/meta/vector it was built from."""

    def __init__(self, ids: list[str], docs: list[str], metas: list[dict],
                 embeddings: list | None = None):
        self.ids = ids
        self.docs = docs
        self.metas = metas
        self.bm25 = BM25Okapi([_tokenize(d) for d in docs])
        # document text -> its STORED embedding. `vectorstore.get_all()` already
        # returns these (it has to: `scroll(with_vectors=True)` is how the index
        # is read back), and they were being discarded — after which the
        # grounding guardrail recomputed them, with the same model and the same
        # "passage: " prefix, on every single answer. See `vectors()`.
        self.vectors: dict[str, list[float]] = {}
        if embeddings and len(embeddings) == len(docs) and len(docs) <= _MAX_CACHED_VECTORS:
            self.vectors = {
                doc: vec for doc, vec in zip(docs, embeddings) if vec is not None
            }

    def search_scored(self, question: str, k: int) -> list[tuple[str, float]]:
        scores = self.bm25.get_scores(_tokenize(question))
        ranked = sorted(range(len(scores)), key=lambda i: scores[i], reverse=True)
        return [(self.ids[i], float(scores[i])) for i in ranked[:k]]

    def search(self, question: str, k: int) -> list[str]:
        return [cid for cid, _ in self.search_scored(question, k)]


@lru_cache(maxsize=1)
def _index() -> _Index:
    rows = vectorstore.get_all()  # every chunk: id, document, metadata, embedding
    return _Index(
        [r["id"] for r in rows],
        [r["document"] for r in rows],
        [r["metadata"] for r in rows],
        [r.get("embedding") for r in rows],
    )


def search(question: str, k: int) -> list[str]:
    """Return up to k chunk ids ranked by BM25 keyword relevance."""
    return _index().search(question, k)


def search_scored(question: str, k: int) -> list[tuple[str, float]]:
    """Like search(), but return (chunk_id, bm25_score) pairs for inspection."""
    return _index().search_scored(question, k)


def document_vectors() -> dict[str, list[float]]:
    """Stored embedding for each indexed chunk, keyed by its exact text.

    Exists so the grounding guardrail can stop re-deriving something the index
    already contains. `grounding.check` embeds the answer's sentences AND the
    retrieved chunks to compare them; the chunk half is a fixed property of the
    corpus that was computed at ingest, written into Qdrant, and read back into
    this process at startup. Recomputing it meant six extra forward passes
    through a 560M-parameter model per answer — twice over, on any answer the
    repair path re-checked — for vectors that were already in memory.

    The key is the chunk's exact document text because that is what a caller
    holds: passages travel through retrieval as `(text, metadata)` pairs with no
    id attached. Identical text under two ids collapses to one entry, which is
    correct — the same text has the same vector.

    Empty when the corpus is too large to cache (see `_MAX_CACHED_VECTORS`) or
    when the store returned no vectors; callers must treat a miss as "embed it
    yourself", never as "no support".
    """
    return _index().vectors


def corpus() -> dict[str, tuple[str, dict]]:
    """id -> (chunk_text, metadata) for every indexed chunk.

    The single source of truth retrieve.py maps fused ids back through, so dense
    and sparse results resolve to identical chunk text/metadata.
    """
    idx = _index()
    return {i: (d, m) for i, d, m in zip(idx.ids, idx.docs, idx.metas)}
