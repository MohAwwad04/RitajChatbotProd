"""An unverified corpus must not answer questions — QA remediation, Phase 1.

On 2026-08-20 the quarantined development corpus was published deliberately, as
`unverified-2026-08-20`, so the assistant would say something while an
authorized Ritaj acquisition path was pursued. The two-round QA pass is what
that bought: a confident nine-faculties answer, a per-credit tuition rate
offered as a program's fee, and a document set whose sources are off-domain and
partly `SAMPLE` placeholder text.

Withdrawing the pointer alone would leave the next person one one-line edit away
from re-publishing it. So the refusal is a policy in code, and these tests are
the policy:

  * the artifact is refused by name, with the reason;
  * production refuses to start with the check disabled;
  * chat answers NO_CORPUS ("factual answers are off, the page finder still
    works") rather than NOT_READY ("try again shortly"), which would be advice
    that can never come true;
  * navigation keeps working throughout, because it needs neither corpus nor
    model nor quota.
"""

from __future__ import annotations

import json

import pytest
from starlette.testclient import TestClient

from ritaj import api, corpus, errors, readiness
from ritaj.config import settings


@pytest.fixture
def client():
    with TestClient(api.app) as c:
        yield c


@pytest.fixture
def artifact(tmp_path, monkeypatch):
    """A published artifact whose `verified` flag the test chooses."""
    def publish(version: str, *, verified: bool, note: str = "") -> None:
        root = tmp_path / "corpus"
        (root / version).mkdir(parents=True, exist_ok=True)
        (root / version / "manifest.json").write_text(json.dumps({
            "version": version, "chunks": 92, "documents": 0,
            "verified": verified, "provenance_note": note,
        }), encoding="utf-8")
        (root / "CURRENT").write_text(f"# a comment line\n{version}\n", encoding="utf-8")
        (root / "PREVIOUS").write_text("older-version\n", encoding="utf-8")
        monkeypatch.setattr(corpus, "CORPUS_ROOT", root)
        monkeypatch.setattr(corpus, "CURRENT_POINTER", root / "CURRENT")
        monkeypatch.setattr(corpus, "PREVIOUS_POINTER", root / "PREVIOUS")
    return publish


def test_the_pointer_ignores_comments_so_a_withdrawal_can_explain_itself(artifact):
    """A bare empty file cannot say whether the corpus was withdrawn or lost."""
    artifact("verified-2026-09-01", verified=True)
    assert corpus.current_version() == "verified-2026-09-01"
    corpus.CURRENT_POINTER.write_text(
        "# WITHDRAWN — see data/archive/README.md\n#\n# nothing is published\n",
        encoding="utf-8")
    assert corpus.current_version() is None


def test_the_rollback_target_survives_a_withdrawal(artifact):
    artifact("verified-2026-09-01", verified=True)
    assert corpus.previous_version() == "older-version"
    assert corpus.summary()["rollback_to"] == "older-version"


def test_an_unverified_artifact_is_refused_by_name_and_reason(artifact):
    artifact("unverified-2026-08-20", verified=False,
             note="publish the quarantined dev corpus")
    problem = corpus.serving_problem()
    assert problem
    assert "unverified-2026-08-20" in problem
    assert "quarantined dev corpus" in problem
    assert corpus.summary()["serving_problem"] == problem


def test_a_verified_artifact_is_served(artifact):
    artifact("verified-2026-09-01", verified=True)
    assert corpus.serving_problem() is None


def test_no_published_corpus_is_its_own_stated_reason(artifact, monkeypatch):
    artifact("verified-2026-09-01", verified=True)
    corpus.CURRENT_POINTER.write_text("# withdrawn\n", encoding="utf-8")
    assert corpus.serving_problem() == "no corpus version is published"


def test_the_check_can_be_disabled_for_development_only(artifact, monkeypatch):
    artifact("unverified-2026-08-20", verified=False)
    monkeypatch.setattr(settings, "require_verified_corpus", False)
    assert corpus.serving_problem() is None


def test_production_refuses_to_start_with_the_check_disabled(monkeypatch):
    """The development escape hatch must not be reachable in production."""
    monkeypatch.setattr(settings, "environment", "production")
    monkeypatch.setattr(settings, "require_verified_corpus", False)
    from ritaj import config
    assert any("REQUIRE_VERIFIED_CORPUS" in p for p in config.check_production_config())


def test_boot_refuses_an_unverified_artifact_before_touching_the_store(artifact, monkeypatch):
    """The refusal has to happen before a restore copies anything anywhere."""
    from ritaj import bootstrap

    artifact("unverified-2026-08-20", verified=False)
    called = []
    monkeypatch.setattr(bootstrap, "restore_artifact", lambda: called.append(1))
    with pytest.raises(RuntimeError, match="refusing to serve this corpus"):
        bootstrap.initialize(allow_build=False)
    assert called == []


def test_the_refusal_is_categorized_as_a_corpus_problem_not_an_outage(artifact):
    """/ready reports a category, and this one has to be the corpus category.

    It is what makes chat answer NO_CORPUS instead of NOT_READY, and the two
    give a student opposite advice.
    """
    exc = RuntimeError("refusing to serve this corpus: artifact x is marked unverified")
    assert readiness._categorize(exc) == "CORPUS_UNAVAILABLE"


# --- the HTTP surface --------------------------------------------------------
def test_chat_answers_no_corpus_while_nothing_is_published(client, artifact, monkeypatch):
    """Even a process that reached `ready` some other way must fail closed."""
    artifact("unverified-2026-08-20", verified=False)
    monkeypatch.setattr(settings, "startup_init", True)
    monkeypatch.setattr(readiness, "is_ready", lambda: True)

    response = client.post("/v2/chat", json={"message": "كم كلية في الجامعة؟"})
    assert response.status_code == 503
    body = response.json()
    assert body["code"] == "NO_CORPUS"
    # Fact-free: an error emitted because the system is not working properly
    # must not assert anything that could itself be wrong.
    assert "9" not in body["message"] and "تسع" not in body["message"]


def test_capabilities_reports_retrieval_as_unavailable(client, artifact, monkeypatch):
    artifact("unverified-2026-08-20", verified=False)
    monkeypatch.setattr(settings, "startup_init", True)
    monkeypatch.setattr(readiness, "is_ready", lambda: True)

    modes = client.get("/capabilities").json()["modes"]
    assert modes["retrieval_ready"] is False
    assert modes["ready"] is False


def test_navigation_keeps_working_with_no_corpus(client, artifact, monkeypatch):
    """The capability that survives. It needs no corpus, no model, no quota."""
    artifact("unverified-2026-08-20", verified=False)
    monkeypatch.setattr(settings, "startup_init", True)

    actions = client.get("/v2/navigation/actions")
    assert actions.status_code == 200
    assert actions.json()["actions"]

    resolved = client.post("/v2/navigation/resolve",
                           json={"message": "افتح تسجيل المساقات"})
    assert resolved.status_code == 200
    assert resolved.json()["action"]["url"].startswith("https://ritaj.birzeit.edu/")

    modes = client.get("/capabilities").json()["modes"]
    assert modes["navigation_ready"] is True


def test_the_error_code_is_the_one_that_says_retrying_will_not_help():
    """NO_CORPUS and NOT_READY give opposite advice; the difference is the point."""
    no_corpus = errors.NO_CORPUS().public("en")
    not_ready = errors.NOT_READY().public("en")
    assert "try again" in not_ready["message"].lower()
    assert "try again" not in no_corpus["message"].lower()
    assert "page finder" in no_corpus["message"].lower()


def test_the_repository_currently_publishes_no_corpus():
    """The shipped state, asserted so a re-publish is a deliberate act.

    If this fails because a VERIFIED artifact was published, that is the good
    failure: update this test to assert the new version is served.
    """
    assert corpus.current_version() is None
    assert corpus.previous_version() == "unverified-2026-08-20"
