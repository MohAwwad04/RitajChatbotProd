"""Small, provenance-bound lookup for dates visible on Ritaj's calendar.

Only observed rows are answered. The signed-in browser snapshot is for local
review; production refuses this lookup and must use approved-source ingestion.
Age and exact event matching prevent a stale term from becoming advice.
"""

from __future__ import annotations

import re
from datetime import date, timedelta
from functools import lru_cache
from pathlib import Path
from urllib.parse import urlparse

import yaml

from . import arabic
from .config import production

DATA = Path(__file__).resolve().parents[2] / "data" / "calendar_facts.yaml"
_MONTHS_AR = ("", "كانون الثاني", "شباط", "آذار", "نيسان", "أيار", "حزيران",
              "تموز", "آب", "أيلول", "تشرين الأول", "تشرين الثاني", "كانون الأول")
_DAYS_AR = ("الاثنين", "الثلاثاء", "الأربعاء", "الخميس", "الجمعة", "السبت", "الأحد")
_TERMS = {
    "fall-2026": ("Fall Semester 2026/2027", "الفصل الأول 2026/2027"),
    "spring-2027": ("Spring Semester 2026/2027", "الفصل الثاني 2026/2027"),
    "summer-2027": ("Summer Course 2026/2027", "الدورة الصيفية 2026/2027"),
    "fall-2027": ("Fall Semester 2027/2028", "الفصل الأول 2027/2028"),
}


@lru_cache(maxsize=1)
def snapshot() -> dict:
    try:
        data = yaml.safe_load(DATA.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            return {}
        url = urlparse(data.get("source_url", ""))
        if url.scheme != "https" or url.hostname != "ritaj.birzeit.edu":
            return {}
        return data
    except (OSError, ValueError, yaml.YAMLError):
        return {}


def _current_term(on: date) -> str | None:
    if on < date(2026, 9, 19):
        return None
    if on < date(2027, 2, 20):
        return "fall-2026"
    if on < date(2027, 7, 13):
        return "spring-2027"
    if on < date(2027, 9, 15):
        return "summer-2027"
    return "fall-2027"


def _term(query: str, on: date) -> str | None:
    if not set(re.findall(r"\b20\d{2}\b", query)).issubset({"2026", "2027", "2028"}):
        return None
    if "2027/2028" in query:
        return "fall-2027"
    if "2028" in query:
        return None
    if "2026" in query and "2026/2027" not in query and any(
        word in query for word in ("spring", "summer", "second semester",
                                  "الفصل الثاني", "الفصل التاني", "صيف")
    ):
        return None
    if "2027" in query and "2026/2027" not in query and any(
        word in query for word in ("fall", "first semester", "الفصل الاول")
    ):
        return "fall-2027"
    # A bare year spans multiple terms. Do not turn it into the current term.
    if "2027" in query and "2026/2027" not in query and not any(
        word in query for word in ("spring", "summer", "fall", "second semester",
                                  "first semester", "الفصل الثاني", "الفصل التاني",
                                  "الفصل الاول", "صيف", "الدوره الصيفيه")
    ):
        return None
    if any(word in query for word in ("spring", "second semester", "الفصل الثاني", "الفصل التاني")):
        return "spring-2027"
    if any(word in query for word in ("summer", "صيف", "الدوره الصيفيه")):
        return "summer-2027"
    if any(word in query for word in ("fall", "first semester", "الفصل الاول")):
        return "fall-2026"
    current = _current_term(on)
    if "next semester" in query or "الفصل القادم" in query:
        return {"fall-2026": "spring-2027", "spring-2027": "summer-2027",
                "summer-2027": "fall-2027"}.get(current)
    return current


def _event(query: str) -> str | None:
    if any(word in query for word in ("academic staff", "faculty start", "الهييه الاكاديميه")):
        return "staff_start"
    if any(word in query for word in ("withdraw", "انسحاب")):
        if any(word in query for word in ("last", "deadline", "end", "اخر موعد", "ينتهي")):
            return "withdrawal_deadline"
        return "withdrawal_start"
    if any(word in query for word in ("add/drop", "add drop", "late registration", "التسجيل المتاخر", "تعديل التسجيل")):
        if any(word in query for word in ("last", "deadline", "end", "اخر موعد", "ينتهي")):
            return "add_drop_deadline"
        return None
    if any(word in query for word in ("exam", "امتحان")):
        if any(word in query for word in ("end", "finish", "last", "ينتهي", "نهايه")):
            return "exams_end"
        return "exams_start"
    if any(word in query for word in ("submit grades", "grade deadline", "تسليم العلامات")):
        return "grades_deadline"
    if any(word in query for word in ("last day of teaching", "classes end", "teaching end", "اخر يوم تدريس")):
        return "teaching_end"
    if any(word in query for word in ("start", "begin", "first day", "teaching", "classes", "متي يبدا", "متى يبدأ", "بدء", "بدايه", "تدريس")):
        return "teaching_start"
    return None


def _format_date(value: date, locale: str) -> str:
    if locale == "ar":
        return f"{_DAYS_AR[value.weekday()]} {value.day} {_MONTHS_AR[value.month]} {value.year}"
    return f"{value.strftime('%A')}, {value.day} {value.strftime('%B')} {value.year}"


def _sentence(event: str, term: str, when: date, locale: str) -> str:
    title = _TERMS[term][0 if locale == "en" else 1]
    date_text = _format_date(when, locale)
    en = {
        "staff_start": f"Academic staff start for {title}: {date_text}.",
        "teaching_start": f"Teaching for {title} starts on {date_text}.",
        "add_drop_deadline": f"The add/drop and late registration deadline for {title} is {date_text}.",
        "withdrawal_start": f"Withdrawal with a W grade for {title} starts on {date_text}.",
        "withdrawal_deadline": f"The last day to withdraw with a W grade in {title} is {date_text}.",
        "teaching_end": f"The last teaching day for {title} is {date_text}.",
        "exams_start": f"Final exams for {title} start on {date_text}.",
        "exams_end": f"Final exams for {title} end on {date_text}.",
        "grades_deadline": f"The grade submission deadline for {title} is {date_text}.",
    }
    ar = {
        "staff_start": f"بدء دوام أعضاء الهيئة الأكاديمية في {title}: {date_text}.",
        "teaching_start": f"يبدأ التدريس في {title} يوم {date_text}.",
        "add_drop_deadline": f"آخر موعد للتسجيل المتأخر وتعديل التسجيل في {title}: {date_text}.",
        "withdrawal_start": f"تبدأ فترة الانسحاب بعلامة W في {title} يوم {date_text}.",
        "withdrawal_deadline": f"آخر موعد للانسحاب بعلامة W من {title}: {date_text}.",
        "teaching_end": f"آخر يوم تدريس في {title}: {date_text}.",
        "exams_start": f"تبدأ الامتحانات النهائية في {title} يوم {date_text}.",
        "exams_end": f"تنتهي الامتحانات النهائية في {title} يوم {date_text}.",
        "grades_deadline": f"آخر موعد لتسليم العلامات في {title}: {date_text}.",
    }
    return (ar if locale == "ar" else en)[event]


def answer(question: str, locale: str = "en", *, on: date | None = None) -> dict | None:
    """Return a supported calendar fact with provenance, else None."""
    # A transcribed, signed-in browser observation cannot become release content
    # through a YAML flag. Production needs the approved-source ingestion path.
    if production():
        return None
    data = snapshot()
    if not data:
        return None
    today = on or date.today()
    try:
        captured = date.fromisoformat(data["captured_at"])
        max_age = int(data.get("max_age_days", 0))
    except (KeyError, TypeError, ValueError):
        return None
    if max_age < 1 or today < captured or today > captured + timedelta(days=max_age):
        return None
    query = arabic.normalize_light(question).lower()
    query = re.sub(r"\s+", " ", query)
    term = _term(query, today)
    event = _event(query)
    if not term or not event or term not in _TERMS:
        return None
    try:
        when = date.fromisoformat(data["events"][term][event])
    except (KeyError, TypeError, ValueError):
        return None
    language = "ar" if locale == "ar" else "en"
    return {
        "answer": _sentence(event, term, when, language),
        "url": data["source_url"],
        "captured_at": data["captured_at"],
        "event": event,
        "term": term,
    }
