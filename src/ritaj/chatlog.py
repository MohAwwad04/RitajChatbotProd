"""Interaction telemetry — aggregate by default, raw text only on opt-in.

This log used to store every question and answer verbatim, forever, with no
retention limit and no redaction, and rendered it in the admin console. Students
type identifiers into chat ("my ID is 1191234, why is my registration blocked?"),
so that file accumulated personal data the service has no reason to keep.

Two modes (`CHAT_LOG_MODE`):

  * **aggregate** (default) — what operating the service actually needs:
    verdicts, block categories, latencies, source ids, error codes, client and
    language. No question text, no answer text.
  * **full** — question and answer text as well, redacted, and only with an
    explicit opt-in plus a stated retention period. Intended for a supervised
    pilot with informed participants, not for general availability.

Both modes redact before writing. `CHAT_LOG_RETENTION_DAYS` is enforced on read
(`recent()` filters) AND on append (`_maybe_purge()` rewrites the file on a date
roll-over or every 200 entries), so an old entry stops being visible and then
stops existing — rather than "we intend to delete it" living in a policy
document. The append half was missing until 2026-08-25: the only caller of
`purge_expired()` was the admin console's button.

## Current mode

`full`, 7-day retention, set by the operator on 2026-08-25 so the pilot can see
which questions the assistant answers badly. Both student-facing privacy
documents say so, and `scripts/check_privacy.py` reads `chat_log_mode` and
`chat_log_retention_days` from the config — changing either without updating the
disclosures fails the build.
"""

from __future__ import annotations

import json
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import redact
from .config import settings

_PATH = Path(settings.chat_log_path)
_lock = threading.Lock()

# Amortised retention. `purge_expired()` rewrites the whole file, so it must not
# run on every append — but it has to run *somewhere*, and until 2026-08-25 the
# only caller was the manual button in the admin console. Its own docstring said
# "called on a schedule and after writes"; nothing called it either way, so an
# expired entry stopped being VISIBLE (recent() filters) and stayed on disk
# indefinitely.
#
# That was survivable while the log held counts. It is not survivable now that
# `full` mode stores the student's words under a stated 7-day retention: a
# retention period that is only applied on read is a retention period that has
# not happened.
#
# Purge when the UTC date rolls over, or every _PURGE_EVERY appends, whichever
# comes first. The date trigger is what makes retention hold on a quiet service
# (the interesting case — a deployment nobody is using still has to forget), and
# the counter bounds how far a busy one can drift inside one day.
_PURGE_EVERY = 200
_appends_since_purge = 0
_last_purge_day: str | None = None


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _expired(entry: dict, cutoff: datetime) -> bool:
    stamp = entry.get("ts")
    if not stamp:
        return False
    try:
        return datetime.fromisoformat(stamp) < cutoff
    except ValueError:
        return False


def record(
    question: str,
    answer: str,
    *,
    verdict: str | None = None,
    repaired: bool = False,
    blocked: str | None = None,
    injection: bool = False,
    user: str | None = None,
    session: str | None = None,
    client: str | None = None,
    request_id: str | None = None,
    sources: list[str] | None = None,
    latency_ms: float | None = None,
    stages: dict | None = None,
    error_code: str | None = None,
) -> None:
    """Append one interaction (best-effort; never raises)."""
    entry = {
        "ts": _now().isoformat(timespec="seconds"),
        "request_id": request_id,
        # A session id groups one conversation's turns. It is client-generated
        # and random, so it identifies a chat, not a student.
        "session": session,
        "client": client,
        "verdict": verdict,
        "repaired": repaired,
        "blocked": blocked,
        "injection": injection,
        "error_code": error_code,
        "latency_ms": round(latency_ms, 1) if latency_ms is not None else None,
        # Milliseconds per pipeline stage — retrieval, rerank, generation,
        # grounding. Operational only: no question text, no identifiers, so it
        # is recorded in every telemetry mode. Without it "answers take 20-30 s"
        # was a complaint with nowhere to point; the streamed route, which is
        # the one the extension uses, recorded no latency at all.
        "stages": stages or None,
        # Which approved documents were used — the operational question ("is the
        # corpus answering?") without the student's words.
        "sources": sources or [],
        "question_chars": len(question or ""),
        "answer_chars": len(answer or ""),
    }

    if settings.chat_log_mode == "full":
        entry["question"] = redact.text(question)
        entry["answer"] = redact.text(answer)
        # `user` is a self-reported display name. It only exists in full mode,
        # and the portal no longer asks for one (Phase 8).
        entry["user"] = redact.text(user)

    line = json.dumps(entry, ensure_ascii=False)
    with _lock:
        try:
            with _PATH.open("a", encoding="utf-8") as fh:
                fh.write(line + "\n")
        except OSError:
            pass
    _maybe_purge()


def _maybe_purge() -> None:
    """Enforce retention on the way in, cheaply. Never raises.

    Called after the append and OUTSIDE the lock, because `purge_expired()`
    takes the same lock and rewrites the file. Logging must never be able to
    fail a request, so every path here swallows.
    """
    global _appends_since_purge, _last_purge_day

    today = _now().strftime("%Y-%m-%d")
    with _lock:
        _appends_since_purge += 1
        due = _last_purge_day != today or _appends_since_purge >= _PURGE_EVERY
        if not due:
            return
        _last_purge_day = today
        _appends_since_purge = 0
    try:
        purge_expired()
    except Exception:  # noqa: BLE001 — telemetry must not break answering
        pass


def recent(limit: int = 200) -> list[dict]:
    """Most recent interactions, newest first, excluding expired entries."""
    if not _PATH.exists():
        return []
    try:
        lines = _PATH.read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    cutoff = _now() - timedelta(days=settings.chat_log_retention_days)
    out = []
    for raw in lines[-limit * 2:]:
        raw = raw.strip()
        if not raw:
            continue
        try:
            entry = json.loads(raw)
        except ValueError:
            continue
        if _expired(entry, cutoff):
            continue
        out.append(entry)
    out.reverse()
    return out[:limit]


def purge_expired() -> int:
    """Delete entries past the retention period. Returns how many were removed.

    Called after writes via `_maybe_purge()` (date roll-over, or every
    `_PURGE_EVERY` appends) and from the admin console's purge button.
    Retention that is only applied on read leaves the data on disk, which is
    exactly the thing the policy promises not to do.
    """
    if not _PATH.exists():
        return 0
    cutoff = _now() - timedelta(days=settings.chat_log_retention_days)
    with _lock:
        try:
            lines = _PATH.read_text(encoding="utf-8").splitlines()
        except OSError:
            return 0
        kept: list[str] = []
        removed = 0
        for raw in lines:
            if not raw.strip():
                continue
            try:
                entry = json.loads(raw)
            except ValueError:
                removed += 1
                continue
            if _expired(entry, cutoff):
                removed += 1
                continue
            kept.append(raw)
        if removed:
            try:
                _PATH.write_text("\n".join(kept) + ("\n" if kept else ""), encoding="utf-8")
            except OSError:
                return 0
        return removed


def summary(limit: int = 1000) -> dict:
    """Aggregate counters for the admin console — no per-interaction text."""
    entries = recent(limit)
    verdicts: dict[str, int] = {}
    blocked: dict[str, int] = {}
    latencies = []
    for entry in entries:
        verdicts[entry.get("verdict") or "none"] = verdicts.get(entry.get("verdict") or "none", 0) + 1
        if entry.get("blocked"):
            blocked[entry["blocked"]] = blocked.get(entry["blocked"], 0) + 1
        if entry.get("latency_ms"):
            latencies.append(entry["latency_ms"])
    latencies.sort()

    def pct(p: float) -> float | None:
        if not latencies:
            return None
        return latencies[min(len(latencies) - 1, int(len(latencies) * p))]

    return {
        "mode": settings.chat_log_mode,
        "retention_days": settings.chat_log_retention_days,
        "interactions": len(entries),
        "verdicts": verdicts,
        "blocked": blocked,
        "injection_flagged": sum(1 for e in entries if e.get("injection")),
        "repaired": sum(1 for e in entries if e.get("repaired")),
        "latency_p50_ms": pct(0.5),
        "latency_p95_ms": pct(0.95),
        # Median milliseconds per pipeline stage, so the console answers "which
        # stage is the 20 seconds?" rather than only "it was 20 seconds".
        "stage_p50_ms": _stage_percentiles(entries, 0.5),
        "stage_p95_ms": _stage_percentiles(entries, 0.95),
    }


def _stage_percentiles(entries: list[dict], p: float) -> dict:
    """Percentile per stage name across `entries`, over the rows that have one.

    Each stage is ranked independently: an entry that abstained has no
    `generate` timing at all, and averaging it in as a zero would report a
    generation stage that is faster than it has ever been.
    """
    buckets: dict[str, list[float]] = {}
    for entry in entries:
        for name, ms in (entry.get("stages") or {}).items():
            if isinstance(ms, (int, float)) and not name.endswith("_n"):
                buckets.setdefault(name, []).append(float(ms))
    out = {}
    for name, values in buckets.items():
        values.sort()
        out[name] = round(values[min(len(values) - 1, int(len(values) * p))], 1)
    return dict(sorted(out.items(), key=lambda kv: kv[1], reverse=True))


def reset_for_tests() -> None:
    """Forget the purge bookkeeping (tests only)."""
    global _appends_since_purge, _last_purge_day
    with _lock:
        _appends_since_purge = 0
        _last_purge_day = None


def clear() -> None:
    with _lock:
        try:
            _PATH.unlink(missing_ok=True)
        except OSError:
            pass
