"""Regressions found by the 22 Nov 2026 before-release review.

Live, with the hosted vector store unreadable, every question that reached
retrieval answered a plain-text `500 Internal Server Error` while /live, /ready
and /health reported OK; reviewed-alias answers left no chat-log row; and the
committed corpus artifact could not be restored with the pinned qdrant-client.
"""

import json
import shutil
from pathlib import Path

import pytest
from starlette.testclient import TestClient

from ritaj import api, corpus
from ritaj.api import app
from ritaj.config import settings

FUZZY = "where can i see my marks for this semester"   # reaches retrieval, no alias


def _broken_store(*_args, **_kwargs):
    raise ConnectionError("vector store unreachable")


@pytest.fixture
def recorded(monkeypatch):
    rows: list[dict] = []
    monkeypatch.setattr(api.chatlog, "record",
                        lambda question, answer, **kw: rows.append({"q": question, **kw}))
    monkeypatch.setattr(api.ratelimit, "check", lambda *args: None)
    monkeypatch.setattr("ritaj.api._require_ready", lambda: None)
    return rows


def _events(text: str) -> list[dict]:
    return [json.loads(line.removeprefix("data: ")) for line in text.splitlines()
            if line.startswith("data: ")]


def test_navigation_only_store_failure_degrades_to_site_map(monkeypatch, recorded):
    monkeypatch.setattr(settings, "navigation_only", True)
    monkeypatch.setattr(api, "retrieve", _broken_store)
    response = TestClient(app).post("/v2/chat", json={"message": FUZZY, "locale": "en"})
    assert response.status_code == 200
    body = response.json()
    assert body["navigation"]["url"] == "https://ritaj.birzeit.edu/site-map"
    assert body["grounding"]["verdict"] == "abstained"      # what published clients render
    assert recorded[-1]["verdict"] == "retrieval_unavailable"  # what the operator alerts on


def test_navigation_only_stream_store_failure_degrades_to_site_map(monkeypatch, recorded):
    monkeypatch.setattr(settings, "navigation_only", True)
    monkeypatch.setattr(api, "retrieve", _broken_store)
    response = TestClient(app).post("/v2/chat/stream", json={"message": FUZZY, "locale": "en"})
    assert response.status_code == 200
    events = _events(response.text)
    assert [e["type"] for e in events] == ["blocked", "navigation", "done"]
    assert events[1]["action"]["url"] == "https://ritaj.birzeit.edu/site-map"
    assert recorded[-1]["verdict"] == "retrieval_unavailable"


def test_full_rag_store_failure_is_a_stable_not_ready(monkeypatch, recorded):
    monkeypatch.setattr(settings, "navigation_only", False)
    monkeypatch.setattr(api.generate, "condense", lambda message, history: message)
    monkeypatch.setattr(api, "retrieve", _broken_store)
    response = TestClient(app).post("/v2/chat", json={"message": FUZZY, "locale": "en"})
    assert response.status_code == 503
    assert response.json()["code"] == "NOT_READY"


def test_unexpected_exception_leaves_as_internal_code_with_request_id(monkeypatch):
    def explode(_message):
        raise RuntimeError("boom")
    monkeypatch.setattr(api.guardrails, "check_scope", explode)
    response = TestClient(app, raise_server_exceptions=False).post(
        "/v2/chat", json={"message": "anything"})
    assert response.status_code == 500
    body = response.json()
    assert body["code"] == "INTERNAL"
    assert body["request_id"] and response.headers["X-Request-ID"] == body["request_id"]
    assert "boom" not in response.text


@pytest.mark.parametrize("path", ["/v2/chat", "/v2/chat/stream"])
def test_reviewed_alias_answers_are_logged(recorded, path):
    response = TestClient(app).post(path, json={"message": "open course registration"})
    assert response.status_code == 200
    assert recorded and recorded[-1]["verdict"] == "reviewed_navigation"
    assert recorded[-1]["sources"] == ["navigation:course-registration"]


def test_published_artifact_restores_with_the_pinned_client(tmp_path):
    """The committed CURRENT artifact must open with the installed qdrant-client.

    The October artifact carried collection fields from a newer client and
    failed at open; the existing restore tests built their own artifact and so
    could never see it.
    """
    from qdrant_client import QdrantClient

    artifact = corpus.artifact_dir()
    if artifact is None or not (artifact / "qdrant").is_dir():
        pytest.skip("no embedded store in the published artifact")
    expected = json.loads((artifact / "manifest.json").read_text(encoding="utf-8"))["chunks"]
    target = Path(tmp_path) / "qdrant"
    shutil.copytree(artifact / "qdrant", target)
    client = QdrantClient(path=str(target))
    try:
        counts = {c.name: client.count(c.name).count for c in client.get_collections().collections}
    finally:
        client.close()
    assert sum(counts.values()) == expected
