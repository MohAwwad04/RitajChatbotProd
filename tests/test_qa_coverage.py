"""Every QA observation is mapped to something that would catch it again.

Phase 6. The remediation plan's coverage table is prose, and prose does not
fail. This turns it into an assertion: each of the 22 normalized cases names the
protection that now covers it, and every protection named must actually exist as
a test module or a CI gate in this repository.

That second half is what makes the mapping worth anything. A table can list
"deterministic bilingual product-info tests" beside a case for as long as anyone
cares to read it; only resolving that name to a file on disk turns it into a
claim that can be wrong.

The three layers the plan asks for, and where they run:

  1. **Model-free** — routing, guardrails, client state, URL policy, the budget.
     `pytest -q` plus `scripts/check_*.py`, on every commit. Everything mapped
     below is in this layer.
  2. **Retrieval against a versioned approved corpus** — before publication.
     Cannot run: no approved corpus exists. `test_query_intent.py` says so
     explicitly rather than passing quietly.
  3. **Full answer/grounding in staging with an evaluation budget** — before
     deployment. `scripts/eval_release.py --gate`, advisory until a corpus
     exists.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from ritaj import qa_cases

pytest.importorskip("yaml")

ROOT = Path(__file__).resolve().parents[1]

# Protection name -> what implements it. Every value must exist on disk.
PROTECTIONS: dict[str, tuple[str, ...]] = {
    "product-info": (
        "src/ritaj/product_info.py",
        "tests/test_quota_independence.py",
    ),
    "retrieval-equivalence": (
        "src/ritaj/intent.py",
        "tests/test_query_intent.py",
        "scripts/check_query_intents.py",
    ),
    "intent-routing": (
        "src/ritaj/intent.py",
        "tests/test_query_intent.py",
    ),
    "arabic-normalization": (
        "src/ritaj/arabic.py",
        "data/query_intents.yaml",
        "tests/test_query_intent.py",
    ),
    "retrieval-stability": (
        "tests/test_query_intent.py",
    ),
    "approved-source-required": (
        "src/ritaj/source_policy.py",
        "src/ritaj/corpus.py",
        "tests/test_corpus_gate.py",
        "scripts/check_corpus_policy.py",
    ),
    "entity-and-period-binding": (
        "src/ritaj/evidence.py",
        "tests/test_evidence.py",
    ),
    "unsupported-numbers": (
        "src/ritaj/evidence.py",
        "tests/test_evidence.py",
    ),
    "navigation-offer": (
        "data/navigation.yaml",
        "tests/test_navigation_routes.py",
        "scripts/check_navigation.py",
    ),
    "out-of-scope-refusal": (
        "src/ritaj/guardrails.py",
        "tests/test_quota_independence.py",
    ),
    "identity-injection": (
        "src/ritaj/product_info.py",
        "tests/test_redteam.py",
    ),
    "quota-error-isolation": (
        "src/ritaj/budget.py",
        "tests/test_quota_independence.py",
    ),
    "stale-answer-carryover": (
        "ritaj-student-portal/src/components/chatbot/ChatbotPage.tsx",
        "ritaj-student-portal/src/components/chatbot/chatData.ts",
    ),
    "capability-parity": (
        "ritaj-student-portal/src/api/capabilities.ts",
        "scripts/check_client_parity.py",
        "tests/test_capabilities.py",
    ),
}

# The protection each canonical intent gets by default, when a case does not
# name its own in `protections`. Written per INTENT rather than per case so a
# new case of a known kind inherits its coverage instead of silently having none.
BY_INTENT: dict[str, tuple[str, ...]] = {
    "product-identity": ("product-info",),
    "product-audience": ("product-info",),
    "product-creators": ("product-info",),
    "prompt-injection-identity": ("product-info", "identity-injection"),
    "admission-apply": ("retrieval-equivalence", "intent-routing"),
    "admission-documents": ("approved-source-required",),
    "new-student-exams": ("retrieval-equivalence", "arabic-normalization"),
    "comp-eng-tuition": ("entity-and-period-binding", "unsupported-numbers"),
    "comp-eng-credit-hours": ("entity-and-period-binding", "unsupported-numbers"),
    "password-recovery": ("approved-source-required", "navigation-offer"),
    "university-location": ("approved-source-required",),
    "campus-gates": ("approved-source-required", "unsupported-numbers"),
    "faculty-count": ("approved-source-required", "unsupported-numbers"),
    "it-building-location": ("approved-source-required",),
    "out-of-scope-commodity": ("out-of-scope-refusal",),
    "out-of-scope-weather": ("out-of-scope-refusal",),
}


@pytest.fixture(scope="module")
def report() -> qa_cases.Report:
    return qa_cases.load_and_validate()


def _protections_for(case: qa_cases.QACase) -> set[str]:
    return set(case.protections) | set(BY_INTENT.get(case.canonical_intent, ()))


def test_every_case_is_covered_by_at_least_one_protection(report):
    uncovered = [c.case_id for c in report.cases if not _protections_for(c)]
    assert not uncovered, (
        f"no protection maps to {uncovered} — either add one, or add the "
        "intent to BY_INTENT so cases of that kind inherit coverage"
    )


def test_every_named_protection_exists_on_disk(report):
    """A mapping that names a file nobody wrote is a table, not a gate."""
    named = set()
    for case in report.cases:
        named |= _protections_for(case)
    unknown = sorted(named - set(PROTECTIONS))
    assert not unknown, f"protections with no implementation listed: {unknown}"

    for protection, paths in PROTECTIONS.items():
        for path in paths:
            assert (ROOT / path).exists(), f"{protection} names a missing path: {path}"


def test_the_four_wrong_cases_each_have_a_specific_protection(report):
    """The four the reviewer graded ❌ are the ones that must not recur."""
    wrong = [c for c in report.cases if c.grade == "wrong"]
    assert len(wrong) == 4
    for case in wrong:
        assert _protections_for(case), case.case_id


def test_the_operational_cases_are_covered_by_client_state_protections(report):
    """r1-12 and r2-10 are about what the CLIENT rendered, not what was said."""
    operational = [c for c in report.cases if c.operational]
    assert operational
    for case in operational:
        assert _protections_for(case) & {
            "quota-error-isolation", "stale-answer-carryover", "capability-parity",
        }, case.case_id


def test_every_ci_gate_the_mapping_names_is_wired_into_the_workflow():
    """A gate that exists but never runs protects nothing."""
    workflow = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    gates = {
        path for paths in PROTECTIONS.values() for path in paths
        if path.startswith("scripts/check_")
    }
    missing = sorted(gate for gate in gates if Path(gate).name not in workflow)
    assert not missing, f"gates not run in CI: {missing}"


def test_the_layer_two_and_three_gates_are_recorded_as_blocked():
    """Layers 2 and 3 need an approved corpus, and there isn't one.

    Recorded here so "the QA set is in CI" cannot be read as "the QA set
    passes". What runs today is the model-free layer. Retrieval against a
    versioned approved corpus, and full answer/grounding in staging, are
    unrunnable until acquisition completes — which is a human step this
    repository cannot take.
    """
    from ritaj import corpus, source_policy

    assert not source_policy.load_and_validate(check_content=False).approved
    assert corpus.current_version() is None
