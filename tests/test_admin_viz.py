"""Admin plot must depict the current corpus and the same evidence as live RAG."""

import numpy as np
import pytest

from ritaj import retrieve, viz
from ritaj.config import settings


def _row(cid, embedding):
    return {"id": cid, "embedding": embedding, "document": f"Route {cid}",
            "metadata": {"title": cid, "source": cid}}


def test_projection_keeps_small_corpora_and_uses_one_basis(monkeypatch):
    rows = [_row("a", [1.0, 0.0, 0.0]), _row("b", [0.0, 1.0, 0.0])]
    monkeypatch.setattr(viz.vectorstore, "get_all", lambda: rows)
    monkeypatch.setattr(viz.vectorstore, "query", lambda vector, k: [("a", 0.1)])
    monkeypatch.setattr(viz, "embed_query", lambda text: [0.8, 0.2, 0.0])
    viz._fit.cache_clear()
    try:
        shown = viz.points(refresh=True)
        assert len(shown["points"]) == 2
        assert len(shown["explained_variance"]) == 3
        assert shown["explained_variance"][0] == pytest.approx(1.0)
        projected = viz.project_query("schedule", expected_basis=shown["basis_id"])
        assert projected["basis_id"] == shown["basis_id"]
        assert projected["neighbors"] == [{"id": "a", "distance": 0.1}]
        mean, axes, _, _, _ = viz._fit()
        expected = (np.asarray([0.8, 0.2, 0.0]) - mean) @ axes.T
        assert [projected[axis] for axis in ("x", "y", "z")] == pytest.approx(expected)
        rows.append(_row("c", [0.0, 0.0, 1.0]))
        refreshed = viz.points(refresh=True)
        assert len(refreshed["points"]) == 3
        assert refreshed["basis_id"] != shown["basis_id"]
        assert viz.project_query("schedule", expected_basis=shown["basis_id"])["basis_id"] == refreshed["basis_id"]
    finally:
        viz._fit.cache_clear()


def test_projection_rejects_missing_or_mismatched_vectors(monkeypatch):
    monkeypatch.setattr(viz.vectorstore, "get_all", lambda: [])
    viz._fit.cache_clear()
    try:
        assert viz.points(refresh=True)["points"] == []
        with pytest.raises(ValueError, match="no indexed chunks"):
            viz.project_query("schedule")
        monkeypatch.setattr(viz.vectorstore, "get_all", lambda: [_row("a", [1.0, 0.0])])
        monkeypatch.setattr(viz, "embed_query", lambda text: [1.0, 0.0, 0.0])
        assert len(viz.points(refresh=True)["points"]) == 1
        with pytest.raises(ValueError, match="does not match"):
            viz.project_query("schedule")
    finally:
        viz._fit.cache_clear()


def test_projection_basis_ignores_qdrant_float_noise(monkeypatch):
    rows = [_row("a", [0.12341, 0.23452, 0.34563]),
            _row("b", [0.45674, 0.56785, 0.67896])]
    monkeypatch.setattr(viz.vectorstore, "get_all", lambda: rows)
    viz._fit.cache_clear()
    try:
        first = viz.points(refresh=True)
        rows[0]["embedding"][0] += 1e-8
        rows[1]["embedding"][1] -= 1e-8
        second = viz.points(refresh=True)
        assert second["basis_id"] == first["basis_id"]
        assert second["points"] == first["points"]
        rows[0]["embedding"][0] += 0.001
        assert viz.points(refresh=True)["basis_id"] != first["basis_id"]
    finally:
        viz._fit.cache_clear()


def test_trace_final_nodes_match_live_retrieval(monkeypatch):
    question = "Where do I find the recommendation form?"
    queries = [question, "request recommendation letter"]
    passages = {
        "hidden": ("Private account record", {"source": "hidden", "visibility": "authenticated-personal"}),
        "wrong": ("Wrong route", {"source": "wrong", "language": "en"}),
        "right": ("Recommendation Requests", {"source": "right", "language": "en"}),
    }
    calls = []
    monkeypatch.setattr(settings, "navigation_only", True)
    monkeypatch.setattr(retrieve.intent, "queries_for", lambda q, lang: queries)
    monkeypatch.setattr(retrieve, "_dense_many", lambda qs, k:
                        calls.append((qs, k)) or [["hidden", "wrong", "right"],
                                                  ["right", "wrong", "hidden"]])
    monkeypatch.setattr(retrieve.bm25, "search", lambda q, k:
                        ["wrong", "right", "hidden"] if q == question else ["right", "wrong", "hidden"])
    monkeypatch.setattr(retrieve.bm25, "corpus", lambda: passages)
    monkeypatch.setattr(retrieve, "best_scores", lambda qs, chunks:
                        [{"hidden": 1.0, "wrong": 0.1, "right": 0.8}[p[1]["source"]]
                         for p in chunks])

    live = retrieve.retrieve_scored(question, k=1)
    diagnostic = retrieve.trace(question)
    assert [p[1]["source"] for p, _ in live] == diagnostic["final_ids"] == ["right"]
    assert diagnostic["queries"] == queries
    assert len(diagnostic["stages"]) == 7
    assert diagnostic["stages"][-1]["items"][0]["source"] == "right"
    assert all(k == 5 for _, k in calls), "route-only trace must use the live candidate cap"
    assert not diagnostic["abstained"]

    # Just below whatever the navigation floor is configured to (it was a fixed
    # 0.5 until the 24 Nov 2026 recalibration): below the floor must abstain.
    below = retrieve.runtime_config.get("nav_min_relevance") - 0.01
    monkeypatch.setattr(retrieve, "best_scores", lambda qs, chunks: [below] * len(chunks))
    assert retrieve.retrieve_scored(question, k=1) == []
    abstained = retrieve.trace(question)
    assert abstained["final_ids"] == [] and abstained["abstained"]
    assert abstained["stages"][-2]["items"], "raw candidates must remain visible in diagnostics"
