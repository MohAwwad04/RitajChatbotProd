"""Retrieval funnel: hybrid recall (dense + BM25, fused) → rerank → top-k.

Stage 1 (recall): dense search (semantic embeddings) recalls paraphrases and
cross-language matches; BM25 (keyword) nails the exact terms dense search blurs
— course codes, names, fee numbers. They have opposite failure modes, so we run
both and fuse their rankings with Reciprocal Rank Fusion. RRF merges by *rank
position*, not raw score, so it needs no normalization across two very different
scoring scales (cosine distance vs. BM25 relevance). This casts a wide net.

Stage 2 (precision): a cross-encoder reranks the fused candidates by true
(question, chunk) relevance and keeps the best TOP_K (rerank.py).

The public interface is unchanged — retrieve() still returns (chunk, metadata)
pairs — so generate.py and api.py don't need to know how retrieval works.
"""

import re
from datetime import date, datetime, timezone

from . import bm25, intent, readiness, runtime_config, timing, vectorstore
from .config import settings
from .embeddings import embed_queries
from .rerank import best_scores, rerank

# These are tunable from the /admin calibration tab (runtime_config):
#   candidates      — width of the net each recall stage pulls before fusion
#   rrf_k           — rank-smoothing constant in Reciprocal Rank Fusion
#   top_k           — how many reranked chunks become the final answer context
#   min_relevance   — abstention floor: below this, a chunk is not context
#   language_filter — whether to prefer sources in the question's language

# A four-digit year, or an academic year written either way round
# ("2025/2026", "2025-2026"). Used to decide whether a student is deliberately
# asking about a past term, in which case expired records stop being noise and
# become the answer.
_YEAR = re.compile(r"\b(20\d{2})(?:\s*[/–-]\s*(20\d{2}))?\b")
_ARABIC = re.compile(r"[؀-ۿ]")


def _today() -> date:
    return datetime.now(timezone.utc).date()


def query_language(question: str) -> str:
    """'ar' or 'en' — which language's sources should be preferred.

    Any Arabic script at all means Arabic: students routinely mix a Latin course
    code or an English module name into an Arabic question ("كيف أسجل COMP2310؟"),
    and that must not flip the question to English and hide the Arabic sources.
    """
    return "ar" if _ARABIC.search(question) else "en"


def years_mentioned(question: str) -> set[str]:
    """Years the question names explicitly, e.g. {'2025', '2026'}."""
    found: set[str] = set()
    for match in _YEAR.finditer(question):
        found.update(g for g in match.groups() if g)
    return found


def _dense_many(questions: list[str], k: int) -> list[list[str]]:
    """Top-k chunk ids by semantic similarity, for several queries at once.

    Batched deliberately, and this is the seam the recall stage is tested at. A
    question expands to one or two searches; running them one at a time meant a
    separate forward pass through the embedder and a separate round trip to
    Qdrant Cloud for each, strictly in series, before the student saw anything.
    Both are batch APIs, so both are called once.
    """
    if not questions:
        return []
    hits = vectorstore.query_many(embed_queries(questions), k)
    return [[cid for cid, _ in per_query] for per_query in hits]


def _dense(question: str, k: int) -> list[str]:
    """Top-k chunk ids by semantic (embedding) similarity."""
    return _dense_many([question], k)[0]


def _rrf(rankings: list[list[str]], k: int) -> list[str]:
    """Fuse ranked id lists via Reciprocal Rank Fusion; return top-k ids.

    Each list contributes 1 / (rrf_k + rank) to an id's score (rank starting at
    1), so a chunk that ranks well in *both* lists outscores one found by only a
    single retriever.
    """
    rrf_k = runtime_config.get("rrf_k")
    scores: dict[str, float] = {}
    for ranking in rankings:
        for rank, doc_id in enumerate(ranking, start=1):
            scores[doc_id] = scores.get(doc_id, 0.0) + 1.0 / (rrf_k + rank)
    return sorted(scores, key=scores.get, reverse=True)[:k]


def _visible(meta: dict) -> bool:
    """Chunks that may be shown to a student at all.

    A production index only contains approved records, but a development index
    (data/quarantine) does not, and the two must never be confused at answer
    time. This is the last gate before text reaches a prompt.
    """
    visibility = meta.get("visibility", "public")
    return visibility == "public" or (
        visibility == "authenticated-navigation"
        and meta.get("fact_type") == "navigation-route"
        and meta.get("approved") is True
    )


def _effective_penalty(meta: dict, asked_years: set[str], on: date) -> float:
    """0.0 for a currently-effective source; a positive penalty for an expired one.

    Expired records stay searchable — a student asking "what were last year's
    dates?" deserves an answer — but the default must prefer what is in force.
    A rank penalty rather than a hard filter, because the alternative is
    answering a question about 2024 with 2026's calendar, or refusing it.
    """
    effective_to = meta.get("effective_to") or ""
    if not effective_to:
        return 0.0
    try:
        end = date.fromisoformat(effective_to[:10])
    except ValueError:
        return 0.0
    if end >= on:
        return 0.0
    # Expired. If the question names a year inside this record's window, the
    # student asked for it — no penalty.
    starts = (meta.get("effective_from") or "")[:4]
    window_years = {starts, effective_to[:4]} - {""}
    if asked_years & window_years:
        return 0.0
    return runtime_config.get("expired_penalty")


def _language_penalty(meta: dict, wanted: str) -> float:
    """Small penalty for answering in the other language's sources.

    Not a filter: Ritaj publishes plenty of pages in one language only, and
    refusing to use an English page for an Arabic question would abstain on
    questions the corpus can actually answer.
    """
    language = meta.get("language") or ""
    if not language or language == wanted:
        return 0.0
    # A route note records Ritaj's own menu labels, which are English; there is
    # no Arabic twin to prefer. Penalising an Arabic question for matching the
    # only note that exists can never pick a better source — measured on the dev
    # set, it only pushed every Arabic route match below the floor.
    if meta.get("fact_type") == "navigation-route":
        return 0.0
    return runtime_config.get("language_penalty")


def _dedupe(scored: list[tuple[tuple[str, dict], float]]) -> list[tuple[tuple[str, dict], float]]:
    """Drop later chunks from a section already represented, best-first.

    Structure-aware chunking gives consecutive chunks the same "Title > Section"
    header, so a long section can occupy every slot in the context with near-
    identical text — crowding out the other document that actually holds the
    rest of the answer. Keeping the best chunk per section widens what the model
    sees without widening top_k (which costs tokens on a metered provider).
    """
    seen: set[tuple[str, str]] = set()
    out = []
    for passage, score in scored:
        text, meta = passage
        # First line of a structure-aware chunk is its "Title > Section" header.
        section = text.split("\n", 1)[0][:120]
        key = (meta.get("source", ""), section)
        if key in seen:
            continue
        seen.add(key)
        out.append((passage, score))
    return out


def recall_rankings(question: str, candidates: int,
                    queries: list[str] | None = None) -> list[list[str]]:
    """Every ranked id list to fuse, from every query this question expands to.

    One question becomes one or two searches: the student's words (with
    reviewed dialect forms and observed misspellings rewritten), and — when the
    query intent layer identifies exactly one intent — a reviewed canonical
    phrasing of it.

    BM25 sees «كيف اسجل ببيرزيت؟» and «كيف اسجل بالجامعة؟» as unrelated token
    sets, and the dense retriever still ranks by similarity to the words that
    were typed; neither knows they are one question. The canonical phrasing is
    the part that knows, and it is reviewed text, not a generated rewrite.

    The student's own words always come first and always contribute — the
    canonical query widens recall, it never replaces the question.
    """
    queries = queries or intent.queries_for(question, query_language(question))

    # Dense recall for every query in one batch (see `_dense_many`); BM25 is
    # pure Python over an in-memory index and costs nothing worth batching.
    # The interleaved result order is unchanged — one dense ranking and one
    # sparse ranking per query, the student's own words first.
    dense = _dense_many(queries, candidates)
    rankings: list[list[str]] = []
    for query, ids in zip(queries, dense):
        rankings.append(ids)
        rankings.append(bm25.search(query, candidates))
    return rankings


def _rerank_over(question: str, queries: list[str],
                 chunks: list[tuple[str, dict]]) -> list[tuple[tuple[str, dict], float]]:
    """Rerank against the student's question, and against the reviewed intent.

    Widening RECALL is not enough on its own, and it took a measurement to see
    why. Abstention is decided by the CROSS-ENCODER's score against the question
    as typed, so a passage that recall now finds can still be dropped by the
    floor for the same reason it was missed before: the phrasing. Fusing an
    extra ranking moves a candidate's position in the pool and changes nothing
    about the score that decides whether it is evidence at all.

    So each candidate is scored against every query and keeps its BEST score.
    The question being asked is "is this passage relevant to what this student
    wants?", and a reviewed canonical phrasing of their intent is a legitimate
    second way to ask it — it is human-written text from
    `data/query_intents.yaml`, not a rewrite the model produced.

    `max`, never `replace`: a passage that answers the question as typed keeps
    its score whatever the canonical phrasing thinks of it. And the abstention
    floor is untouched — this can lift a passage to the score the same passage
    would have had under the reviewed phrasing, and no higher.

    All of that is one cross-encoder call (`rerank.best_scores`), not one per
    query. It used to be one per query, which meant running a 568M-parameter
    model twice over the same twenty candidates, in series, on a two-core host,
    with the student watching an empty panel — for scores that could have been
    computed in a single batch. Same numbers, same ordering; see best_scores().
    """
    if not chunks:
        return []
    # `question` first so a single-query call is exactly the old behaviour, and
    # so the student's own words are what a tie resolves to.
    all_queries = [question] + [q for q in queries[1:] if q != question]
    scores = best_scores(all_queries, chunks)
    return sorted(zip(chunks, scores), key=lambda pair: pair[1], reverse=True)


def _relevance_floor() -> float:
    if settings.navigation_only:
        return runtime_config.get("nav_min_relevance")
    return runtime_config.get("min_relevance")


def _select(question: str, reranked: list[tuple[tuple[str, dict], float]],
            k: int, on: date) -> list[tuple[tuple[str, dict], float]]:
    """Apply the same language, freshness, dedupe and abstention policy everywhere."""
    wanted_language = query_language(question)
    asked_years = years_mentioned(question)
    adjusted = [
        (
            passage,
            score
            - _effective_penalty(passage[1], asked_years, on)
            - _language_penalty(passage[1], wanted_language),
        )
        for passage, score in reranked
    ]
    adjusted.sort(key=lambda pair: pair[1], reverse=True)
    deduped = _dedupe(adjusted)

    # Route notes need a stronger floor than factual passages so an unrelated
    # question never becomes a confident, wrong menu path.
    floor = _relevance_floor()
    return [(passage, score) for passage, score in deduped if score >= floor][:k]


def retrieve_scored(
    question: str, k: int | None = None, *, on: date | None = None,
    profile: "timing.Profile | None" = None,
) -> list[tuple[tuple[str, dict], float]]:
    """The full funnel, returning (passage, adjusted relevance) best-first.

    Order matters: recall wide, rerank the wide set, then apply metadata
    adjustments and abstention to the reranked scores. Filtering before the
    reranker would discard candidates on metadata the reranker might have shown
    to be irrelevant anyway, and would make the abstention threshold mean
    different things for different questions.
    """
    k = k or runtime_config.get("top_k")
    # Route notes are short and one good route is enough. Scoring twenty on a
    # 2-core Space takes ~12s; five scored routes retain the measured schedule
    # and recommendation matches and take ~4s after warm-up.
    candidates = runtime_config.get("candidates")
    if settings.navigation_only:
        candidates = min(candidates, 5)
    on = on or _today()
    prof = timing.of(profile)

    queries = intent.queries_for(question, query_language(question))
    with prof.span("recall"):
        fused = _rrf(recall_rankings(question, candidates, queries), candidates)
        corpus = bm25.corpus()
        chunks = [corpus[i] for i in fused if i in corpus and _visible(corpus[i][1])]

    with prof.span("rerank"):
        reranked = _rerank_over(question, queries, chunks)

    kept = _select(question, reranked, k, on)

    readiness.mark("first_retrieval")
    return kept


def retrieve(question: str, k: int | None = None, *, on: date | None = None,
             profile: "timing.Profile | None" = None,
             ) -> list[tuple[str, dict]]:
    """Return up to k (chunk_text, metadata) pairs, reranked best-first.

    Empty when nothing clears the relevance floor — the caller must treat that
    as "no source supports an answer", not as "retrieval failed".
    """
    return [passage for passage, _ in retrieve_scored(question, k, on=on, profile=profile)]


# How many candidates each recall stage exposes in the trace (the funnel pulls
# CANDIDATES=20 internally; showing all 20 per stage would swamp the UI).
TRACE_SHOW = 8


def trace(question: str, k: int | None = None) -> dict:
    """Inspect the same retrieval stages and final evidence as retrieve_scored().

    The dashboard used to search only the raw question, use 20 candidates in
    route-only mode, and draw the top raw cross-encoder score as evidence even
    when the live relevance floor rejected it. That made the graph disagree
    with the answer. Diagnostic rankings now use the same batched recall,
    reviewed query expansion, visibility gate and final selection policy.
    """
    k = k or (1 if settings.navigation_only else runtime_config.get("top_k"))
    candidates = runtime_config.get("candidates")
    if settings.navigation_only:
        candidates = min(candidates, 5)
    queries = intent.queries_for(question, query_language(question))
    rankings = recall_rankings(question, candidates, queries)
    corpus = bm25.corpus()
    rrf_k = runtime_config.get("rrf_k")

    def view(cid: str, **extra) -> dict:
        text, meta = corpus.get(cid, ("", {}))
        return {
            "id": cid,
            "title": meta.get("title"),
            "source": meta.get("source"),
            "text": text[:180],
            **extra,
        }

    stages = []
    dense_rank: dict[str, int] = {}
    sparse_rank: dict[str, int] = {}
    for i, query in enumerate(queries):
        dense_ids, sparse_ids = rankings[2 * i:2 * i + 2]
        for rank, cid in enumerate(dense_ids, 1):
            dense_rank[cid] = min(rank, dense_rank.get(cid, rank))
        for rank, cid in enumerate(sparse_ids, 1):
            sparse_rank[cid] = min(rank, sparse_rank.get(cid, rank))
        label = "student question" if i == 0 else "reviewed intent query"
        stages.extend([
            {
                "name": f"Dense recall · {label}", "metric": "rank",
                "note": f"Search: {query}. Qdrant cosine ranking; lower rank is closer.",
                "items": [view(cid, score=rank) for rank, cid in
                          enumerate(dense_ids[:TRACE_SHOW], 1)],
            },
            {
                "name": f"BM25 search · {label}", "metric": "rank",
                "note": f"Search: {query}. Exact-term ranking; lower rank is better.",
                "items": [view(cid, score=rank) for rank, cid in
                          enumerate(sparse_ids[:TRACE_SHOW], 1)],
            },
        ])

    fused_ids = _rrf(rankings, candidates)
    rrf_score: dict[str, float] = {}
    for ranking in rankings:
        for rank, cid in enumerate(ranking, 1):
            rrf_score[cid] = rrf_score.get(cid, 0.0) + 1.0 / (rrf_k + rank)
    stages.append({
        "name": "RRF fusion", "metric": "rrf",
        "note": "Combine every dense and BM25 ranking by position.",
        "items": [view(cid, score=round(rrf_score[cid], 4),
                       dense_rank=dense_rank.get(cid),
                       sparse_rank=sparse_rank.get(cid))
                  for cid in fused_ids[:TRACE_SHOW]],
    })

    pairs = [(corpus[cid], cid) for cid in fused_ids
             if cid in corpus and _visible(corpus[cid][1])]
    id_of = {id(passage): cid for passage, cid in pairs}
    reranked = _rerank_over(question, queries, [passage for passage, _ in pairs])
    selected = _select(question, reranked, k, _today())
    stages.extend([
        {
            "name": "Cross-encoder rerank", "metric": "raw relevance",
            "note": "Best score across the student question and reviewed intent query, before policy.",
            "items": [view(id_of[id(passage)], score=round(score, 3))
                      for passage, score in reranked[:TRACE_SHOW]],
        },
        {
            "name": f"Final evidence · top {k}", "metric": "adjusted relevance",
            "final": True,
            "note": (f"Visible, deduplicated and score ≥ {_relevance_floor():g}; "
                     "language and date penalties applied. Empty means abstain."),
            "items": [view(id_of[id(passage)], score=round(score, 3))
                      for passage, score in selected],
        },
    ])
    return {
        "k": k,
        "queries": queries,
        "stages": stages,
        "final_ids": [id_of[id(passage)] for passage, _ in selected],
        "abstained": not selected,
    }
