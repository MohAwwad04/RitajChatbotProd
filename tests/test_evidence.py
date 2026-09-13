"""A number in an answer must exist in a cited source — Phase 4.

QA case r1-04 is the shape of the failure:

    «كم قسط هندسة الحاسوب؟»  →  "most programs are 125 JD per credit hour"

Supported, cited, and not an answer to the question asked. One arithmetic step
from there — rate × plan hours — produces a total that exists in no source and
reads exactly like a published fact. These tests hold three lines:

  * every fee, hour count, gate count, date and phone number in an answer must
    appear in a cited source;
  * a per-credit rate and a plan total may not be combined unless their sources
    agree on program and period;
  * a conflict abstains with a targeted clarification, rather than picking.

Model-free: the answer text is supplied, so what is under test is the gate, not
a model's behaviour.
"""

from __future__ import annotations

import pytest

from ritaj import evidence, generate

RITAJ = "https://ritaj.birzeit.edu"


@pytest.fixture
def unit_grounding(monkeypatch):
    """Keep finalize tests model-free and independent of a live Qdrant store."""
    from ritaj import bm25, grounding

    monkeypatch.setattr(bm25, "document_vectors", lambda: {})
    monkeypatch.setattr(
        grounding,
        "embed_passages",
        lambda texts: [[1.0] for _ in texts],
    )


def _passage(text: str, **meta):
    base = {"source": "s", "title": "t", "url": f"{RITAJ}/reg/", "language": "en"}
    base.update(meta)
    return (text, base)


# --- which numbers count as claims -------------------------------------------
def test_a_numbered_procedure_asserts_no_numeric_claims():
    """Otherwise every step-by-step answer the assistant can give would abstain."""
    answer = ("1. Apply online. 2. Upload your Tawjihi transcript. "
              "3. Sit the English placement test. 4. Pay and collect your account.")
    assert evidence.claims_in(answer) == []


def test_a_fee_a_credit_count_a_gate_count_a_year_and_a_phone_are_claims():
    answer = ("The rate is 125 JD per credit hour, the plan is 160 credits, "
              "the campus has 4 gates, registration opened in 2026, "
              "and the office number is 022982960.")
    kinds = {claim.kind for claim in evidence.claims_in(answer)}
    assert kinds == {"fee", "hours", "count", "date", "phone"}


def test_arabic_numerals_and_units_are_recognized():
    answer = "الرسوم ١٢٥ ديناراً للساعة المعتمدة، والخطة ١٦٠ ساعة."
    claims = {(c.value, c.kind) for c in evidence.claims_in(answer)}
    assert ("125", "fee") in claims
    assert ("160", "hours") in claims


def test_thousands_separators_do_not_create_a_different_number():
    supported = evidence.review(
        "The seat reservation fee is 1,250 NIS.",
        [_passage("Seat reservation: 1250 NIS.")],
    )
    assert supported.ok, supported.reason


# --- the gate ----------------------------------------------------------------
def test_a_figure_present_in_the_cited_source_passes():
    review = evidence.review(
        "The credit-hour rate is 125 JD [1].",
        [_passage("Tuition is 125 JD per credit hour for most programs.")],
    )
    assert review.ok


def test_a_figure_absent_from_every_source_is_refused():
    review = evidence.review(
        "The credit-hour rate is 140 JD [1].",
        [_passage("Tuition is 125 JD per credit hour for most programs.")],
    )
    assert not review.ok
    assert "140" in review.reason


def test_a_computed_total_is_refused_even_though_both_inputs_are_real():
    """The r1-04 failure taken one step further, which is where it does damage.

    125 × 160 = 20000 is arithmetically correct and appears in no snapshot. A
    number the university did not publish is not a number to hand a student.
    """
    passages = [
        _passage("Tuition is 125 JD per credit hour.",
                 fact_type="fee-per-credit", cohort="2026/2027"),
        _passage("The Computer Engineering plan totals 160 credit hours.",
                 fact_type="plan-total-hours", program_id="computer-engineering",
                 cohort="2026/2027"),
    ]
    review = evidence.review(
        "Computer Engineering costs about 20000 JD in total [1][2].", passages)
    assert not review.ok
    assert "20000" in review.reason


def test_quoting_the_two_source_facts_separately_is_allowed():
    """Abstention is not the goal — refusing to INVENT is."""
    passages = [
        _passage("Tuition is 125 JD per credit hour.",
                 fact_type="fee-per-credit", program_id="computer-engineering",
                 cohort="2026/2027"),
        _passage("The Computer Engineering plan totals 160 credit hours.",
                 fact_type="plan-total-hours", program_id="computer-engineering",
                 cohort="2026/2027"),
    ]
    review = evidence.review(
        "The rate is 125 JD per credit hour [1] and the plan is 160 credit hours [2].",
        passages)
    assert review.ok, review.reason


def test_support_is_judged_against_the_cited_sources_not_all_of_them():
    """A number in a source the answer did not cite is not support for it."""
    passages = [
        _passage("Tuition is 125 JD per credit hour."),
        _passage("Late registration costs 300 JD.", source="other"),
    ]
    review = evidence.review("The fee is 300 JD [1].", passages)
    assert not review.ok


def test_an_uncited_answer_is_judged_against_everything_retrieved():
    """Missing citations are answer_checks' business, not a reason to abstain."""
    review = evidence.review(
        "The credit-hour rate is 125 JD.",
        [_passage("Tuition is 125 JD per credit hour.")],
    )
    assert review.ok


# --- entity and period binding ------------------------------------------------
def test_a_rate_and_a_total_from_different_programs_conflict():
    passages = [
        _passage("Tuition is 125 JD per credit hour.",
                 fact_type="fee-per-credit", program_id="business", cohort="2026"),
        _passage("The plan totals 160 credit hours.",
                 fact_type="plan-total-hours",
                 program_id="computer-engineering", cohort="2026"),
    ]
    review = evidence.review(
        "The rate is 125 JD [1] and the plan is 160 hours [2].", passages)
    assert not review.ok
    assert "different things" in review.reason or "more than one" in review.reason


def test_two_totals_for_one_program_in_different_years_conflict():
    passages = [
        _passage("The plan totals 160 credit hours.",
                 fact_type="plan-total-hours",
                 program_id="computer-engineering", cohort="2025"),
        _passage("The plan totals 160 credit hours.",
                 source="b", fact_type="plan-total-hours",
                 program_id="computer-engineering", cohort="2026"),
    ]
    review = evidence.review("The plan is 160 credit hours [1][2].", passages)
    assert not review.ok
    assert "more than one" in review.reason


def test_sources_whose_effective_windows_never_overlap_conflict():
    passages = [
        _passage("Tuition is 125 JD per credit hour.", fact_type="fee-per-credit",
                 program_id="computer-engineering", cohort="2024",
                 effective_from="2024-09-01", effective_to="2025-08-31"),
        _passage("Tuition is 125 JD per credit hour.", source="b",
                 fact_type="fee-per-credit", program_id="computer-engineering",
                 cohort="2024", effective_from="2026-09-01"),
    ]
    review = evidence.review("The rate is 125 JD [1][2].", passages)
    assert not review.ok
    assert "never overlap" in review.reason


def test_a_procedural_answer_may_cite_sources_from_different_programs():
    """Conflicts only matter when the answer actually quotes a figure."""
    passages = [
        _passage("Apply online during the admission window.",
                 fact_type="prose", program_id="business"),
        _passage("Upload your Tawjihi transcript.",
                 source="b", fact_type="prose", program_id="computer-engineering"),
    ]
    review = evidence.review("Apply online, then upload your transcript [1][2].",
                             passages)
    assert review.ok, review.reason


# --- what the student is told -------------------------------------------------
def test_the_refusal_is_in_the_language_of_the_question():
    assert "Registration" in evidence.clarification("How much is the fee?")
    assert "التسجيل" in evidence.clarification("كم القسط؟")


def test_the_refusal_states_no_figure_of_its_own():
    """An abstention emitted because a number was wrong must contain none."""
    for text in (evidence.CLARIFY_EN, evidence.CLARIFY_AR):
        assert not evidence.claims_in(text)


def test_finalize_never_emits_the_invented_total(unit_grounding):
    """Whichever guardrail catches it, the number must not reach the student.

    Two independent gates can refuse this — the grounding checker (the sentence
    is not supported) and the evidence gate (the figure is in no source). The
    guarantee the student depends on is the same either way, and asserting the
    outcome rather than the mechanism is what keeps this test honest when one
    of them changes.
    """
    passages = [_passage("Tuition is 125 JD per credit hour.")]
    final, _report, repaired = generate.finalize(
        "Computer Engineering costs 20000 JD in total [1].", passages,
        "كم قسط هندسة الحاسوب؟")
    assert repaired
    assert "20000" not in final


def test_the_evidence_gate_is_what_fires_when_grounding_passes(monkeypatch):
    """An answer the grounding checker accepts can still be a fabricated fact.

    Grounding asks "is this sentence supported by some source?". A sentence
    whose every word paraphrases the source and whose number is invented can
    pass that and still be wrong, which is the whole reason this gate exists.
    """
    from ritaj import grounding

    monkeypatch.setattr(grounding, "check",
                        lambda *_a, **_k: {"verdict": "ok", "n_claims": 1,
                                           "uncited_claims": 0})
    passages = [_passage("Tuition is 125 JD per credit hour.")]
    final, report, repaired = generate.finalize(
        "Computer Engineering costs 20000 JD in total [1].", passages,
        "كم قسط هندسة الحاسوب؟")
    assert repaired
    assert report["verdict"] == "unsupported_numbers"
    assert report["evidence"]["unsupported_numbers"] == [
        {"value": "20000", "kind": "fee"}
    ]
    assert final == evidence.clarification("كم قسط هندسة الحاسوب؟")


def test_finalize_lets_a_supported_answer_through_and_reports_the_check(unit_grounding):
    passages = [_passage("Tuition is 125 JD per credit hour.")]
    final, report, repaired = generate.finalize(
        "The credit-hour rate is 125 JD [1].", passages, "how much per credit?")
    assert "125" in final
    assert report["evidence"]["ok"] is True
    assert report["evidence"]["numeric_claims"] == 1


@pytest.mark.parametrize("answer", [
    "The campus has 7 gates [1].",
    "Registration opens on 2027-01-15 [1].",
    "Call 022982960 for help [1].",
    "There are 12 faculties [1].",
])
def test_gate_counts_dates_phones_and_counts_are_all_covered(answer):
    """The plan names these five kinds explicitly; none may pass unsupported."""
    review = evidence.review(answer, [_passage("Registration opens in week one.")])
    assert not review.ok, answer
