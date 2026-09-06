"""The pipeline does each expensive thing once.

Answers were taking 20–30 s against a 12 s target, and nothing could say which
stage was responsible: `/chat` started its stopwatch after retrieval had already
run, and `/chat/stream` — the route the extension uses — recorded no latency at
all. 881 of 888 logged interactions carried no timing.

These tests pin the four things that changed once there were numbers. Every one
of them is about *call count*, not wall-clock: a timing assertion is flaky on a
shared runner, while "the cross-encoder is invoked once per answer, not twice"
is exactly the property that was violated and is deterministic to check.
"""

import numpy as np
import pytest

from ritaj import bm25, chatlog, embeddings, generate, grounding, rerank, runtime_config


# --- the cross-encoder is asked once, not once per query ---------------------

class _CountingCrossEncoder:
    def __init__(self):
        self.calls = 0
        self.pairs = 0

    def predict(self, pairs, **_kw):
        self.calls += 1
        self.pairs += len(pairs)
        # A deterministic, query-dependent score so "best across queries" is
        # actually distinguishable from "the first query's score".
        return np.asarray([float(len(q) + len(d) % 7) for q, d in pairs])


def test_best_scores_makes_one_model_call_for_every_query(monkeypatch):
    model = _CountingCrossEncoder()
    monkeypatch.setattr(rerank, "_model", lambda: model)
    passages = [(f"chunk {i}", {}) for i in range(20)]

    rerank.best_scores(["question one", "reviewed canonical phrasing"], passages)

    assert model.calls == 1, "two queries must not mean two forward passes"
    assert model.pairs == 40, "every (query, chunk) pair is still scored"


def test_best_scores_is_the_max_across_queries_in_passage_order(monkeypatch):
    model = _CountingCrossEncoder()
    monkeypatch.setattr(rerank, "_model", lambda: model)
    passages = [("alpha", {}), ("beta", {}), ("gamma", {})]
    queries = ["q", "a much longer query"]

    got = rerank.best_scores(queries, passages)

    per_query = [
        [float(len(q) + len(doc) % 7) for doc, _ in passages] for q in queries
    ]
    expected = [max(col) for col in zip(*per_query)]
    assert got == expected
    # Order matters: callers zip this straight back onto `passages`.
    assert len(got) == len(passages)


def test_best_scores_of_one_query_matches_reranking_by_that_query(monkeypatch):
    """The single-query path must be exactly what it replaced."""
    model = _CountingCrossEncoder()
    monkeypatch.setattr(rerank, "_model", lambda: model)
    passages = [(f"chunk {i}", {}) for i in range(6)]

    batched = rerank.best_scores(["how do I register?"], passages)
    # (passage, metadata) pairs are unhashable, so index by identity.
    scored = {id(p): s
              for p, s in rerank.rerank_scored("how do I register?", passages,
                                               len(passages))}

    assert [scored[id(p)] for p in passages] == pytest.approx(batched)


# --- grounding does not re-derive vectors the index already holds ------------

def _fake_embedder(monkeypatch):
    """A deterministic embedder that records what it was asked to embed."""
    asked: list[list[str]] = []

    def encode(texts, normalize_embeddings=True, **_kw):
        asked.append(list(texts))
        out = []
        for text in texts:
            rng = np.random.default_rng(abs(hash(text)) % (2**32))
            vec = rng.normal(size=16)
            out.append(vec / np.linalg.norm(vec))
        return np.asarray(out)

    monkeypatch.setattr(embeddings, "_model", lambda: type("M", (), {"encode": staticmethod(encode)}))
    return asked


def test_grounding_reuses_stored_chunk_vectors(monkeypatch):
    """The chunk half of the comparison is a lookup, not six forward passes."""
    asked = _fake_embedder(monkeypatch)
    texts = ["Tuition is 125 JD per credit hour.", "Registration opens 1 September."]
    stored = dict(zip(texts, embeddings.embed_passages(texts)))
    asked.clear()
    monkeypatch.setattr(bm25, "document_vectors", lambda: stored)

    passages = [(t, {"source": "s"}) for t in texts]
    grounding.check("The rate is 125 JD [1].", passages)

    embedded = [t for call in asked for t in call]
    assert not any(text in " ".join(embedded) for text in texts), (
        "retrieved chunks were embedded again although the index holds their vectors"
    )


@pytest.mark.parametrize("stored", [
    pytest.param({}, id="cache-empty"),
    pytest.param(None, id="cache-raises"),
])
def test_grounding_falls_back_to_embedding_when_the_cache_cannot_help(monkeypatch, stored):
    """A cache miss must cost accuracy nothing — it is an optimisation only."""
    _fake_embedder(monkeypatch)
    texts = ["Tuition is 125 JD per credit hour.", "Registration opens 1 September."]
    want = np.asarray(embeddings.embed_passages(texts), dtype=float)

    def raises():
        raise RuntimeError("store unreachable")

    monkeypatch.setattr(bm25, "document_vectors",
                        raises if stored is None else (lambda: stored))
    assert np.allclose(grounding._chunk_matrix(texts), want)


def test_grounding_chunk_matrix_handles_a_partial_cache(monkeypatch):
    _fake_embedder(monkeypatch)
    texts = ["first chunk of text", "second chunk of text", "first chunk of text"]
    want = np.asarray(embeddings.embed_passages(texts), dtype=float)
    partial = {texts[0]: embeddings.embed_passages([texts[0]])[0]}
    monkeypatch.setattr(bm25, "document_vectors", lambda: partial)

    assert np.allclose(grounding._chunk_matrix(texts), want)


# --- the follow-up rewrite is a call an operator can decline -----------------

def test_condense_makes_no_provider_call_when_the_budget_is_zero(monkeypatch):
    """0 tokens = the rewrite is off, and off must mean no round trip at all."""
    called = []
    monkeypatch.setattr(generate, "chat", lambda *a, **k: called.append(1) or "rewritten")
    monkeypatch.setattr(runtime_config, "get",
                        lambda key: 0 if key == "condense_max_tokens"
                        else runtime_config.DEFAULTS[key])

    history = [{"role": "user", "content": "how do I register?"},
               {"role": "assistant", "content": "Through Ritaj."}]
    assert generate.condense("what about the summer term?", history) == \
        "what about the summer term?"
    assert not called


def test_condense_budget_leaves_room_for_the_models_reasoning():
    """A rewrite budget below the reasoning the model always emits is a call
    that cannot succeed. 150 was the old hard-coded value; it never returned."""
    assert runtime_config.DEFAULTS["condense_max_tokens"] >= 512


# --- the timings actually reach the log -------------------------------------

def test_the_chat_log_carries_the_stage_breakdown(tmp_path, monkeypatch):
    monkeypatch.setattr(chatlog, "_PATH", tmp_path / "log.jsonl")
    chatlog.record("q", "a", verdict="grounded",
                   latency_ms=1234.5,
                   stages={"retrieve": 900.0, "rerank": 800.0, "generate": 300.0})

    import json
    entry = json.loads((tmp_path / "log.jsonl").read_text(encoding="utf-8").strip())
    assert entry["latency_ms"] == 1234.5
    assert entry["stages"]["rerank"] == 800.0


def test_stage_percentiles_rank_each_stage_independently():
    """An abstained turn has no `generate` timing; counting it as zero would
    report a generation stage faster than it has ever been."""
    entries = [
        {"stages": {"retrieve": 100.0, "generate": 9000.0}},
        {"stages": {"retrieve": 200.0}},                      # abstained
        {"stages": {"retrieve": 300.0, "generate": 11000.0}},
    ]
    p50 = chatlog._stage_percentiles(entries, 0.5)
    assert p50["generate"] == 11000.0   # median of the two that generated
    assert p50["retrieve"] == 200.0
    # Slowest stage first — the console's whole job is to point at it.
    assert list(p50) == ["generate", "retrieve"]
