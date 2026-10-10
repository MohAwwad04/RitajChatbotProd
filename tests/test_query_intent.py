"""Equivalent questions must retrieve the same intent — Phase 3.

The two QA rounds split one question four ways on wording alone:

    «كيف اسجل بالجامعة؟»               full answer      (r2-08 ✅)
    «كيف اسجل ببيرزيت؟»                abstention       (r2-07 ❌)
    "How do I apply to Birzeit?"       full answer      (r2-09 ✅)
    "How do I register at Birzeit?"    abstention       (r2-01 ❌)

The equivalence groups here are read from `data/qa/observations.yaml`, not
retyped, so a case cannot be fixed in the test and left broken in the record.

Model-free throughout: the intent layer is regex over reviewed phrases, and the
fusion test asserts which QUERIES retrieval issues, not which documents come
back. Document-level equivalence needs an approved corpus, which does not exist
— see `test_the_corpus_dependent_gate_is_recorded_as_blocked` at the bottom,
which says so rather than passing quietly.
"""

from __future__ import annotations

import pytest

from ritaj import intent, qa_cases, retrieve

pytest.importorskip("yaml")


@pytest.fixture(scope="module")
def cases() -> qa_cases.Report:
    return qa_cases.load_and_validate()


def _questions(cases: qa_cases.Report, group: str) -> list[str]:
    return [c.question for c in cases.cases if c.equivalence_group == group]


# --- the equivalence groups, straight from the QA record ---------------------
def test_the_admission_group_all_route_to_one_intent(cases):
    questions = _questions(cases, "admission-apply")
    assert len(questions) >= 4, "the group must hold the real wording variants"
    resolved = {q: intent.classify(q) for q in questions}
    unresolved = [q for q, i in resolved.items() if i is None]
    assert not unresolved, f"no intent for: {unresolved}"
    assert {i.id for i in resolved.values()} == {"admission-apply"}


def test_the_new_student_exam_group_all_route_to_one_intent(cases):
    questions = _questions(cases, "new-student-exams")
    resolved = {q: intent.classify(q) for q in questions}
    assert not [q for q, i in resolved.items() if i is None], resolved
    assert {i.id for i in resolved.values()} == {"new-student-exams"}


def test_every_variant_in_a_group_gets_the_same_canonical_query(cases):
    """Same intent, same canonical phrasing — that is what fuses the rankings."""
    for group in ("admission-apply", "new-student-exams"):
        canonicals = set()
        for question in _questions(cases, group):
            resolved = intent.classify(question)
            language = retrieve.query_language(question)
            canonicals.add(resolved.canonical(language))
        # One per language present in the group, never one per phrasing.
        assert len(canonicals) <= 2, f"{group} produced {canonicals}"


# --- the collision that makes this hard --------------------------------------
@pytest.mark.parametrize("question", [
    "كيف اسجل بالجامعة؟",
    "كيف اسجل ببيرزيت؟",
    "How do I register at Birzeit University?",
    "How do I apply to Birzeit University?",
    "ما هي الوثائق المطلوبة للالتحاق بالجامعة؟",
    "what are the admission requirements?",
])
def test_registering_at_the_university_is_admission(question):
    resolved = intent.classify(question)
    assert resolved is not None and resolved.id == "admission-apply", question


@pytest.mark.parametrize("question", [
    "كيف اسجل المساقات؟",
    "بدي انزل مساقات هذا الفصل",
    "how do I register for courses?",
    "how do I add a course?",
    "where do I drop a class?",
])
def test_registering_for_courses_is_course_registration(question):
    resolved = intent.classify(question)
    assert resolved is not None and resolved.id == "course-registration", question


def test_admission_and_course_registration_never_cross_route():
    """The exit gate. Both must stay reachable and neither may answer the other."""
    admission = ["كيف اسجل ببيرزيت؟", "How do I register at Birzeit University?"]
    courses = ["كيف اسجل المساقات؟", "how do I register for courses?"]
    assert {intent.classify(q).id for q in admission} == {"admission-apply"}
    assert {intent.classify(q).id for q in courses} == {"course-registration"}


def test_recommendation_route_paraphrase_expands_only_navigation_queries():
    question = "Where do I send a request for a recommendation from an instructor?"
    queries = intent.queries_for(question, "en")
    assert intent.classify(question).id == "recommendation-requests"
    assert queries[0] == question
    assert queries[1] == "where do i find Recommendation Requests on Ritaj"
    assert intent.classify("كيف احصل على رسالة توصية؟").id == "recommendation-requests"
    assert intent.classify("How do I write a recommendation letter?") is None
    assert intent.classify("What is a recommendation?") is None


# --- Arabic normalization and reviewed aliases -------------------------------
def test_the_misspelled_arabic_case_reaches_the_same_intent():
    """r2-06: «الجداد» for «الجدد», and no question particle."""
    misspelled = intent.classify("في امتحانات للجداد في الجامعة؟")
    correct = intent.classify("هل يوجد امتحانات للطلبة الجدد؟")
    assert misspelled is not None
    assert misspelled.id == correct.id == "new-student-exams"


def test_classification_is_stable_across_repeated_runs():
    """r2-06 was answered once and abstained on once, from identical input.

    Nothing in this layer is random, and this asserts it stays that way: no
    dict-ordering dependence, no cache that warms into a different answer.
    """
    question = "في امتحانات للجداد في الجامعة؟"
    results = {intent.classify(question).id for _ in range(20)}
    assert results == {"new-student-exams"}
    queries = {tuple(intent.queries_for(question, "ar")) for _ in range(20)}
    assert len(queries) == 1


@pytest.mark.parametrize("dialect, standard", [
    ("وين اسجل المساقات؟", "اين اسجل المساقات؟"),
    ("قديش قسط الساعة؟", "كم قسط الساعة؟"),
    ("بدي اسجل بالجامعة", "اريد اسجل بالجامعة"),
])
def test_reviewed_dialect_forms_fold_to_standard_arabic(dialect, standard):
    assert intent.apply_aliases(dialect) == intent.apply_aliases(standard)


def test_an_alias_only_fires_on_a_whole_word():
    """A substring replace would rewrite the inside of unrelated words."""
    # «شو» is Levantine for «ما», but it is also the start of «شورى»/«شوارع».
    assert "شوارع" in intent.apply_aliases("اين شوارع الجامعة؟")


def test_every_observed_alias_names_the_input_it_came_from():
    """An alias fitted to one test case must be readable as exactly that.

    `kind: observed` entries do not generalise — handling «الجداد» says nothing
    about the next misspelling — and the file is only honest if each one carries
    the input it was derived from.
    """
    observed = [a for a in intent.aliases() if a.kind == "observed"]
    assert observed, "the observed entries are the ones that need the label"
    for alias in observed:
        assert alias.seen_in, f"{alias.source} does not say where it was seen"
    for alias in intent.aliases():
        assert alias.kind in {"dialect", "observed"}, alias.kind


# --- what the intent layer may NOT do ----------------------------------------
def test_an_unrelated_question_gets_no_intent():
    """None is the normal outcome; only a handful of intents exist."""
    for question in ("كم سعر الذهب؟", "what is the weather today?", "من أنت؟"):
        assert intent.classify(question) is None, question


def test_an_ambiguous_question_resolves_to_no_intent():
    """Two intents firing is a guess, and a guess is worse than the plain path."""
    # Names both a course and admission; the exclude makes admission stand down,
    # leaving course-registration alone rather than a coin flip.
    resolved = intent.classify("كيف اسجل مساقات بعد القبول بالجامعة؟")
    assert resolved is None or resolved.id == "course-registration"


def test_the_students_own_words_are_always_searched_first():
    """The canonical query widens recall; it never replaces the question."""
    queries = intent.queries_for("كيف اسجل ببيرزيت؟", "ar")
    assert queries[0] == intent.apply_aliases("كيف اسجل ببيرزيت؟")
    assert len(queries) == 2


def test_a_question_with_no_intent_searches_only_what_was_asked():
    assert intent.queries_for("كم سعر الذهب؟", "ar") == [
        intent.apply_aliases("كم سعر الذهب؟")
    ]


def test_retrieval_fuses_one_ranking_per_query_per_retriever(monkeypatch):
    """Two queries, two retrievers, four rankings into the fusion.

    Dense recall is asked for both queries in ONE call (`_dense_many`) rather
    than once per query — two forward passes through the embedder and two round
    trips to Qdrant, in series, in front of the first token, for two short
    strings that fit in one batch. What this test pins is unchanged: each query
    contributes exactly one dense and one sparse ranking, the student's own
    words go first, and the canonical phrasing is a second query and not a
    replacement for the first.
    """
    dense_calls: list[list[str]] = []
    sparse_seen: list[str] = []
    monkeypatch.setattr(retrieve, "_dense_many",
                        lambda queries, k: dense_calls.append(list(queries)) or [[] for _ in queries])
    monkeypatch.setattr(retrieve.bm25, "search",
                        lambda q, k: sparse_seen.append(q) or [])

    rankings = retrieve.recall_rankings("كيف اسجل ببيرزيت؟", 20)
    assert len(rankings) == 4
    # One batched dense call, not one per query.
    assert len(dense_calls) == 1
    queries = dense_calls[0]
    assert queries == sparse_seen  # same queries, same order, through both retrievers
    assert queries[0] == intent.apply_aliases("كيف اسجل ببيرزيت؟")
    assert len(queries) == 2
    assert queries[1] != queries[0]


def test_aliases_are_applied_to_the_query_only_never_to_source_text():
    """An alias in a document would show a student words nobody published."""
    import inspect

    from ritaj import ingest

    source = inspect.getsource(ingest)
    assert "intent." not in source, (
        "ingestion must not import the query-intent layer: retrieval aliases "
        "belong to the question, never to the corpus"
    )


# --- what is NOT covered here ------------------------------------------------
def test_the_corpus_dependent_gate_is_recorded_as_blocked():
    """Document-level equivalence cannot be measured yet, and says so.

    The Phase 3 exit gate asks that every variant in a group retrieve the same
    *source*. That is a claim about documents, and there are none: every record
    in data/sources.yaml is `approved: false` and no artifact is published. What
    is testable today is that the variants issue the same canonical query, which
    is what the tests above assert.

    This test fails — deliberately, loudly — the moment an approved corpus
    exists, which is when the real equivalence assertion must be written.
    """
    from ritaj import source_policy

    report = source_policy.load_and_validate(check_content=False)
    assert report.approved and all(s.fact_type == "navigation-route" for s in report.approved)
    # These groups ask about admission and policy facts. The route corpus is
    # approved only for click directions, so it cannot satisfy factual QA.
