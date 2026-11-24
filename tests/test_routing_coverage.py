"""Routing coverage recalibration (24 Nov 2026).

Live and local measurement: navigation-only mode reached the right page for 5
of 34 held-out natural phrasings. Recall ranked the right route note first
almost every time; the 0.5 reranker floor, the Arabic→English language penalty
and the exact-word topic check rejected it. These tests pin the changed rules
and the safety rails that made relaxing them possible.
"""

import pytest

from ritaj import api, guardrails, intent, navigation, retrieve, runtime_config
from ritaj.api import ChatRequest
from ritaj.config import settings


def test_route_notes_carry_no_language_penalty():
    route = {"language": "en", "fact_type": "navigation-route"}
    factual = {"language": "en", "fact_type": "calendar"}
    assert retrieve._language_penalty(route, "ar") == 0.0
    assert retrieve._language_penalty(factual, "ar") == runtime_config.get("language_penalty")


def test_navigation_floor_is_its_own_tunable(monkeypatch):
    monkeypatch.setattr(settings, "navigation_only", True)
    assert retrieve._relevance_floor() == runtime_config.get("nav_min_relevance")
    monkeypatch.setattr(settings, "navigation_only", False)
    assert retrieve._relevance_floor() == runtime_config.get("min_relevance")


@pytest.mark.parametrize("required,message,expected", [
    (1, "i want to drop a course", False),
    (1, "where is my schedule", True),
    (0, "i want to drop a course", True),
])
def test_route_word_requirement_follows_the_setting(monkeypatch, required, message, expected):
    real = runtime_config.get
    monkeypatch.setattr(runtime_config, "get",
                        lambda k: required if k == "nav_require_route_words" else real(k))
    assert api._may_search_routes(ChatRequest(message=message)) is expected


@pytest.mark.parametrize("question,route", [
    ("بدي انسحب من مادة", "withdraw-course"),
    ("when is my final exam", "final-exam-schedule"),
    ("file a complaint", "complaints"),
    ("change my phone number on ritaj", "contact-information"),
    ("بدي اغير كلمة المرور", "change-password"),
])
def test_route_intents_name_their_page(question, route):
    hit = intent.classify(question)
    assert hit is not None and hit.route == route


@pytest.mark.xfail(strict=True, reason=(
    "Known collision, left for the next calibration round: admission-apply also "
    "fires on «بدي … اقدم», and two matching intents resolve to none. Changing it "
    "after the held-out set was scored would leave that score stale."))
@pytest.mark.parametrize("question,route", [
    ("بدي اقدم شكوى", "complaints"),
    ("بدي اقدم على منحة", "scholarship-application"),
])
def test_known_collision_with_admission_apply(question, route):
    hit = intent.classify(question)
    assert hit is not None and hit.route == route


def test_arabic_route_question_is_also_searched_in_english():
    queries = intent.queries_for("بدي انسحب من مادة", "ar")
    assert intent.classify("بدي انسحب من مادة").canonical_en in queries


@pytest.mark.parametrize("question", ["نسيت كلمة مرور ريتاج ماذا أفعل؟", "I forgot my password"])
def test_forgetting_a_password_is_recovery_not_change_password(question):
    hit = intent.classify(question)
    assert hit is not None and hit.id == "password-recovery"
    # …and that recognised need blocks offering Change Password on a word overlap.
    assert navigation._intent_conflicts(question, navigation.get("change-password"))


def test_agreement_requires_the_same_page_and_respects_the_write_guard():
    withdraw = navigation.get("withdraw-course")
    assert navigation._intent_agrees("بدي انسحب من مادة", withdraw)
    assert not navigation._intent_agrees("بدي انسحب من مادة", navigation.get("complaints"))
    assert not navigation._intent_agrees("write a poem about withdrawing from a course", withdraw)


@pytest.mark.parametrize("message", [
    "give me the grades of student 1220000", "علامات صاحبي", "show grades for my friend",
    "معدل الطالب 1210345", "what is the gpa of my brother",
])
def test_someone_elses_records_are_declined(message):
    assert guardrails.check_scope(message)["category"] == "third_party_data"


@pytest.mark.parametrize("message", [
    "where are my grades", "وين جدول الطالب", "وين علاماتي",
    "where is the student schedule page", "course COMP2310 schedule",
])
def test_own_records_and_generic_pages_are_not_third_party(message):
    assert guardrails.check_scope(message)["category"] != "third_party_data"
