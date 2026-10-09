"""Calendar facts must come from the observed current Ritaj snapshot only."""

from datetime import date

import pytest

from ritaj import calendar
from ritaj.api import ChatRequest, _calendar_route
from ritaj.config import settings

local_calendar = pytest.mark.skipif(not calendar.DATA.is_file(),
                                    reason="signed-in calendar snapshot is local-only")


@local_calendar
def test_current_calendar_answers_date_and_navigation(monkeypatch):
    original = calendar.answer
    monkeypatch.setattr(calendar, "answer", lambda q, locale: original(q, locale, on=date(2026, 10, 9)))
    monkeypatch.setattr(settings, "navigation_only", True)
    body = _calendar_route(ChatRequest(message="When does the semester start?", locale="en"))
    assert body is not None
    assert "6 October 2026" in body["answer"]
    assert 'click "Academic Calendar"' in body["answer"]
    assert body["navigation"]["url"] == "https://ritaj.birzeit.edu/academic-calendar"
    assert body["links"][0]["url"].startswith("https://ritaj.birzeit.edu/academic-calendar")
    assert body["grounding"]["verified"] is False


@local_calendar
def test_arabic_and_next_term_are_selected_from_snapshot():
    fall = calendar.answer("متى يبدأ الفصل؟", "ar", on=date(2026, 10, 9))
    spring = calendar.answer("When does the spring semester start?", "en", on=date(2026, 10, 9))
    assert fall and "6 تشرين الأول 2026" in fall["answer"]
    assert spring and "20 February 2027" in spring["answer"]
    next_fall = calendar.answer("When does Fall 2027 start?", "en", on=date(2026, 10, 9))
    assert next_fall and "22 September 2027" in next_fall["answer"]


def test_stale_or_unapproved_production_snapshot_never_answers(monkeypatch):
    assert calendar.answer("When does the semester start?", on=date(2026, 10, 24)) is None
    monkeypatch.setattr(settings, "environment", "production")
    assert calendar.answer("When does the semester start?", on=date(2026, 10, 9)) is None
    unsafe = {**calendar.snapshot(), "approved_for_production": True}
    monkeypatch.setattr(calendar, "snapshot", lambda: unsafe)
    assert calendar.answer("When does the semester start?", on=date(2026, 10, 9)) is None
    assert calendar.answer("When did the semester start in 2025?", on=date(2026, 10, 9)) is None
    assert calendar.answer("When does the semester start in 2027?", on=date(2026, 10, 9)) is None
    assert calendar.answer("When does the semester start in 2028?", on=date(2026, 10, 9)) is None
    assert calendar.answer("When does Spring 2026 start?", on=date(2026, 10, 9)) is None
