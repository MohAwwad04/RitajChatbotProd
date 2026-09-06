"""The QA observation set is complete, consistent and frozen.

Phase 0 of the remediation plan. The source report miscounted itself, so the
first thing that has to hold is that the normalized set does not: totals are
computed from the records and compared with the source tables, and the digest
over the historical fields is compared with the one committed beside them.

The negative tests matter more than the positive ones. A validator that only
ever sees valid input proves nothing — these construct each malformed record
the gate claims to refuse and assert that it actually does.
"""

from __future__ import annotations

import textwrap

import pytest

from ritaj import qa_cases

yaml = pytest.importorskip("yaml")


@pytest.fixture(scope="module")
def report() -> qa_cases.Report:
    return qa_cases.load_and_validate()


def test_the_committed_set_is_valid(report):
    assert report.ok, "\n".join(str(p) for p in report.problems)


def test_totals_match_the_source_tables(report):
    # The numbers the source report's own tables list: 21 graded rows,
    # 11 correct / 6 incomplete / 4 wrong, plus one row stopped by the quota.
    totals = report.totals()
    assert totals["rows"] == 22
    assert totals["rows_per_round"] == {1: 12, 2: 10}
    assert totals["graded_rows"] == 21
    assert (totals["correct"], totals["incomplete"], totals["wrong"]) == (11, 6, 4)
    assert totals["ungraded"] == 1


def test_the_source_reports_own_discrepancy_is_recorded_not_resolved(report):
    """The report's prose totals differ from its tables. That is a finding."""
    recon = report.reconciliation
    assert recon["claimed_totals"] != recon["table_totals"]
    assert recon["claimed_graded_rows"] == 20
    assert recon["graded_rows"] == 21
    # And the unidentifiable round-1 duplicate is written down rather than
    # invented as a row or dropped in silence.
    assert "unresolved_duplicate_claim" in recon


def test_every_ungraded_case_states_why(report):
    ungraded = [c for c in report.cases if c.grade == "ungraded"]
    assert ungraded, "the quota failure must be present as an operational case"
    for case in ungraded:
        assert (case.ungraded_reason or "").strip()
        assert case.operational


def test_the_quota_failure_is_present_as_an_operational_case(report):
    case = next(c for c in report.cases if c.case_id == "r2-10")
    assert case.grade == "ungraded"
    assert case.duplicate_of == "r2-01"       # marked, not removed
    assert "quota-error-isolation" in case.protections


def test_duplicates_are_marked_rather_than_removed(report):
    """r2-10 repeats r2-01 with a different outcome; both rows survive."""
    ids = {c.case_id for c in report.cases}
    assert {"r2-01", "r2-10"} <= ids
    first = next(c for c in report.cases if c.case_id == "r2-01")
    repeat = next(c for c in report.cases if c.case_id == "r2-10")
    assert first.question == repeat.question
    assert first.grade != repeat.grade


def test_wording_variants_stay_separate_cases_in_one_equivalence_group(report):
    """«كيف اسجل ببيرزيت» and «كيف اسجل بالجامعة» are different retrieval cases."""
    groups = report.equivalence_groups()
    assert set(groups["admission-apply"]) == {
        "r1-03", "r2-01", "r2-07", "r2-08", "r2-09", "r2-10",
    }
    assert set(groups["new-student-exams"]) == {"r2-03", "r2-06"}
    variants = {c.case_id: c.question for c in report.cases
                if c.equivalence_group == "admission-apply"}
    assert len(set(variants.values())) > 1, "the group must contain real variants"


def test_the_misspelled_arabic_case_records_both_of_its_sends(report):
    case = next(c for c in report.cases if c.case_id == "r2-06")
    assert case.repeats == 2
    assert case.grade == "incomplete"
    assert "arabic-normalization" in case.protections


def test_observations_are_frozen_against_the_recorded_digest(report):
    recorded = qa_cases.recorded_digest()
    assert recorded, "run scripts/check_qa_cases.py --record once and commit it"
    assert qa_cases.frozen_digest(report.cases) == recorded


def test_editing_an_observation_changes_the_digest(report):
    """The freeze is only real if a rewrite is detectable."""
    before = qa_cases.frozen_digest(report.cases)
    tampered = [
        qa_cases.QACase(**{**c.__dict__, "grade": "correct"}) if c.case_id == "r2-07" else c
        for c in report.cases
    ]
    assert qa_cases.frozen_digest(tampered) != before


def test_rewrapping_a_line_does_not_change_the_digest(report):
    """Whitespace-only reflow of a folded YAML scalar must not trip the gate."""
    before = qa_cases.frozen_digest(report.cases)
    reflowed = [
        qa_cases.QACase(**{**c.__dict__,
                           "observed_behavior": c.observed_behavior.replace(" ", "\n  ")})
        for c in report.cases
    ]
    assert qa_cases.frozen_digest(reflowed) == before


# --- what the validator must refuse ------------------------------------------
_MINIMAL = """
reconciliation:
  table_totals: {correct: 1, incomplete: 0, wrong: 0}
  graded_rows: 1
  ungraded_rows: 0
  table_rows_round1: 1
cases:
  - case_id: r1-01
    round: 1
    row: 1
    question: "q"
    language: ar
    canonical_intent: demo
    expected_behavior: "e"
    observed_behavior: "o"
    grade: correct
"""


def _write(tmp_path, body: str):
    path = tmp_path / "observations.yaml"
    path.write_text(textwrap.dedent(body), encoding="utf-8")
    return qa_cases.load_and_validate(path)


def test_a_minimal_valid_file_passes(tmp_path):
    assert _write(tmp_path, _MINIMAL).ok


def test_refuses_a_missing_required_field(tmp_path):
    body = _MINIMAL.replace("    grade: correct\n", "")
    report = _write(tmp_path, body)
    assert not report.ok
    assert any(p.field == "grade" for p in report.problems)


def test_refuses_an_unknown_field(tmp_path):
    """A typo'd key must fail loudly rather than being ignored."""
    report = _write(tmp_path, _MINIMAL + "    gradee: correct\n")
    assert not report.ok
    assert any(p.field == "gradee" for p in report.problems)


def test_refuses_a_duplicate_case_id(tmp_path):
    report = _write(tmp_path, _MINIMAL + """
  - case_id: r1-01
    round: 1
    row: 2
    question: "q2"
    language: ar
    canonical_intent: demo
    expected_behavior: "e"
    observed_behavior: "o"
    grade: correct
""")
    assert not report.ok
    assert any("duplicate case id" in p.message for p in report.problems)


def test_refuses_two_cases_claiming_one_source_row(tmp_path):
    report = _write(tmp_path, _MINIMAL + """
  - case_id: r1-02
    round: 1
    row: 1
    question: "q2"
    language: ar
    canonical_intent: demo
    expected_behavior: "e"
    observed_behavior: "o"
    grade: correct
""")
    assert not report.ok
    assert any("already claimed" in p.message for p in report.problems)


def test_refuses_an_ungraded_case_with_no_reason(tmp_path):
    body = _MINIMAL.replace("    grade: correct\n", "    grade: ungraded\n")
    report = _write(tmp_path, body)
    assert not report.ok
    assert any(p.field == "ungraded_reason" for p in report.problems)


def test_accepts_an_ungraded_case_that_states_its_reason(tmp_path):
    body = (_MINIMAL
            .replace("    grade: correct\n",
                     "    grade: ungraded\n    ungraded_reason: \"quota stopped it\"\n")
            .replace("table_totals: {correct: 1, incomplete: 0, wrong: 0}",
                     "table_totals: {correct: 0, incomplete: 0, wrong: 0}")
            .replace("graded_rows: 1", "graded_rows: 0")
            .replace("ungraded_rows: 0", "ungraded_rows: 1"))
    assert _write(tmp_path, body).ok


def test_refuses_a_dangling_duplicate_reference(tmp_path):
    report = _write(tmp_path, _MINIMAL + "    duplicate_of: r9-99\n")
    assert not report.ok
    assert any(p.field == "duplicate_of" for p in report.problems)


def test_refuses_an_equivalence_group_whose_members_disagree(tmp_path):
    body = _MINIMAL.replace(
        "    grade: correct\n", "    grade: correct\n    equivalence_group: g\n")
    report = _write(tmp_path, body + """
  - case_id: r1-02
    round: 1
    row: 2
    question: "q2"
    language: ar
    canonical_intent: something-else
    equivalence_group: g
    expected_behavior: "e"
    observed_behavior: "o"
    grade: correct
""")
    assert not report.ok
    assert any(p.field == "equivalence_group" for p in report.problems)


def test_refuses_totals_that_drifted_from_the_source(tmp_path):
    body = _MINIMAL.replace("{correct: 1, incomplete: 0, wrong: 0}",
                            "{correct: 5, incomplete: 0, wrong: 0}")
    report = _write(tmp_path, body)
    assert not report.ok
    assert any("reconciliation" in p.field for p in report.problems)


def test_refuses_a_bad_grade_or_language(tmp_path):
    for bad, field_name in ((("grade: correct", "grade: excellent"), "grade"),
                            (("language: ar", "language: fr"), "language")):
        report = _write(tmp_path, _MINIMAL.replace(*bad))
        assert not report.ok
        assert any(p.field == field_name for p in report.problems)
