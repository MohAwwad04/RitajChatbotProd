"""The log stores what the privacy policy says it stores, for as long as it says.

`CHAT_LOG_MODE` was set to `full` with a 7-day retention on 2026-08-25, so the
/admin console shows what students actually asked. That turns three sentences in
a policy document into promises this file has to keep:

  * identifiers are masked BEFORE anything reaches disk — not "we are careful",
    a substitution on the way in;
  * records are deleted after the retention period, enforced on read AND on
    append. Until 2026-08-25 the append half did not exist: `purge_expired()`
    was reachable only from a button in the admin console, so an expired entry
    stopped being visible and stayed on disk indefinitely;
  * aggregate mode still stores no text, so turning the pilot off is a real off.

Every test writes to a tmp_path log. None of them touch the real one.
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from ritaj import chatlog
from ritaj.config import settings


@pytest.fixture
def log(tmp_path, monkeypatch):
    """A private log file in `full` mode with a 7-day retention."""
    path = tmp_path / "chat_log.jsonl"
    monkeypatch.setattr(chatlog, "_PATH", path)
    monkeypatch.setattr(settings, "chat_log_mode", "full")
    monkeypatch.setattr(settings, "chat_log_retention_days", 7)
    chatlog.reset_for_tests()
    return path


def _rows(path: Path) -> list[dict]:
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def _seed(path: Path, ages_in_days: list[int]) -> None:
    now = datetime.now(timezone.utc)
    path.write_text("".join(
        json.dumps({"ts": (now - timedelta(days=age)).isoformat(timespec="seconds"),
                    "question": f"{age}d", "answer": "x", "verdict": "ok"}) + "\n"
        for age in ages_in_days
    ), encoding="utf-8")


# --- what is stored ----------------------------------------------------------
def test_full_mode_stores_the_question_and_answer_text(log):
    chatlog.record("كيف اسجل ببيرزيت؟", "خطوات التقديم…", verdict="grounded")
    entry = _rows(log)[0]
    assert entry["question"] == "كيف اسجل ببيرزيت؟"
    assert entry["answer"] == "خطوات التقديم…"


def test_aggregate_mode_stores_no_text_at_all(log, monkeypatch):
    """Turning the pilot off has to be a real off, not a UI change."""
    monkeypatch.setattr(settings, "chat_log_mode", "aggregate")
    chatlog.record("كيف اسجل ببيرزيت؟", "خطوات التقديم…", verdict="grounded")
    entry = _rows(log)[0]
    assert "question" not in entry and "answer" not in entry
    assert entry["question_chars"] == len("كيف اسجل ببيرزيت؟")


@pytest.mark.parametrize("raw, must_not_contain", [
    ("رقمي 1191234 وليش تسجيلي موقوف؟", "1191234"),
    ("my id is 1191234", "1191234"),
    ("email me at 1220166@student.birzeit.edu", "1220166@student.birzeit.edu"),
    ("جوالي +970599123456", "+970599123456"),
    ("password: hunter2secret", "hunter2secret"),
    ("card 4111 1111 1111 1111", "4111 1111 1111 1111"),
])
def test_identifiers_are_masked_before_they_reach_disk(log, raw, must_not_contain):
    """The policy says masked on the way in. This is that claim, on disk."""
    chatlog.record(raw, "ok", verdict="blocked")
    written = log.read_text(encoding="utf-8")
    assert must_not_contain not in written, written


def test_masking_preserves_the_shape_so_the_line_still_reads(log):
    chatlog.record("رقمي 1191234 وايميلي a@b.edu", "ok")
    question = _rows(log)[0]["question"]
    assert "[id]" in question and "[email]" in question
    assert "رقمي" in question and "وايميلي" in question


# --- how long it is kept -----------------------------------------------------
def test_expired_entries_are_invisible_to_the_console(log):
    _seed(log, [0, 6, 8, 40])
    visible = [e["question"] for e in chatlog.recent(50)]
    assert visible == ["6d", "0d"]      # newest first, nothing past 7 days


def test_one_write_removes_expired_entries_from_disk(log):
    """Retention applied only on read leaves the data on disk. It has to go."""
    _seed(log, [0, 6, 8, 40, 90])
    assert len(_rows(log)) == 5
    chatlog.record("fresh", "answer", verdict="ok")
    remaining = [e["question"] for e in _rows(log)]
    assert remaining == ["0d", "6d", "fresh"]


def test_a_quiet_service_still_forgets_when_the_day_rolls_over(log, monkeypatch):
    """The interesting case: a deployment nobody is using must still forget.

    A purge triggered only by volume would let a low-traffic Space hold student
    text well past its stated retention, which is the deployment this actually
    is.
    """
    _seed(log, [0, 30])
    chatlog.reset_for_tests()
    chatlog.record("first write of a new day", "answer")
    assert [e["question"] for e in _rows(log)] == ["0d", "first write of a new day"]


def test_purging_is_amortised_rather_than_run_on_every_append(log, monkeypatch):
    """It rewrites the whole file, so it must not run per message."""
    calls = []
    monkeypatch.setattr(chatlog, "purge_expired", lambda: calls.append(1) or 0)
    chatlog.reset_for_tests()
    for i in range(50):
        chatlog.record(f"q{i}", "a")
    # One purge for the date roll-over, and no more inside 50 writes
    # (_PURGE_EVERY is 200).
    assert len(calls) == 1


def test_a_write_still_succeeds_when_purging_fails(log, monkeypatch):
    """Telemetry must never be able to fail a student's request."""
    def explode():
        raise OSError("disk is full")

    monkeypatch.setattr(chatlog, "purge_expired", explode)
    chatlog.reset_for_tests()
    chatlog.record("q", "a", verdict="ok")     # must not raise
    assert _rows(log)[-1]["question"] == "q"


def test_retention_is_read_from_config_not_hard_coded(log, monkeypatch):
    monkeypatch.setattr(settings, "chat_log_retention_days", 1)
    _seed(log, [0, 3])
    assert [e["question"] for e in chatlog.recent(50)] == ["0d"]


# --- the disclosure has to keep up -------------------------------------------
def test_the_shipped_config_is_the_one_the_policy_describes():
    """A drift check that names both halves, so the failure is readable.

    `scripts/check_privacy.py` enforces the documents against these values. This
    asserts the values themselves are what the operator decided, so a stray
    change to config.py is caught here rather than as a confusing diff in a
    disclosure gate.
    """
    assert settings.chat_log_mode == "aggregate"
    assert settings.chat_log_retention_days == 7
