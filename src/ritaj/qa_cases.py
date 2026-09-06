"""The QA observation set — prose turned into records something can check.

The two QA rounds were written up as an Arabic Markdown report: twelve graded
rows in round 1, ten in round 2 (nine graded), and two summary tables whose
totals do not agree with the rows above them. Prose cannot be a fixture. Worse,
prose *hides* its own inconsistencies: the report's round-1 summary counts 11
questions and claims «كم كلية» was asked twice, while its table lists 12
distinct rows with one such question, and nothing in the document reconciles
the two.

So every observation is restated in `data/qa/observations.yaml` as a record with
a stable id, and this module is what reads it. It exists to make three things
impossible:

  * **losing a row.** `totals()` is computed from the records, and the file's
    own `reconciliation` block states both what the report's tables list and
    what its prose claimed. `check()` fails if the computed totals drift from
    the recorded table totals — so a case cannot be quietly dropped or
    regraded.
  * **rewriting history.** `frozen_digest()` hashes only the fields that
    describe what happened on 2026-08-24 (question, observed behavior, grade,
    round, row). `scripts/check_qa_cases.py` compares it against
    `data/qa/observations.sha256`. Editing an observation to match a fix fails
    the gate; recording a fix means adding a run file under `data/qa/runs/`.
  * **an ungraded row with no reason.** A case that carries no answer-quality
    grade must say why it has none — otherwise "ungraded" becomes the place
    failures go to be forgotten. r2-10 is ungraded because the daily provider
    budget stopped the round, and it says so.

Duplicates are marked (`duplicate_of`), never removed: r2-10 is the same
question as r2-01 and its outcome is different, which is the finding. Wording
variants (`كيف اسجل ببيرزيت` vs `كيف اسجل بالجامعة`) stay separate cases and
are tied together by `equivalence_group` instead, because retrieval has to
treat them as one intent and the whole point is to test that it does.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from pathlib import Path

DATA_DIR = Path(__file__).resolve().parents[2] / "data"
OBSERVATIONS_PATH = DATA_DIR / "qa" / "observations.yaml"
DIGEST_PATH = DATA_DIR / "qa" / "observations.sha256"
RUNS_DIR = DATA_DIR / "qa" / "runs"

# The reviewer's own vocabulary, kept verbatim. "ungraded" is ours, for a row
# the reviewer marked "—" because there was no answer to grade.
GRADES = ("correct", "incomplete", "wrong", "ungraded")
LANGUAGES = ("ar", "en")

REQUIRED_FIELDS = (
    "case_id", "round", "row", "question", "language", "canonical_intent",
    "expected_behavior", "observed_behavior", "grade",
)

# The fields that describe what actually happened. Only these are hashed: the
# specification (`expected_behavior`, `canonical_intent`, `protections`) is ours
# to sharpen as the fix lands, but the history is not.
FROZEN_FIELDS = ("case_id", "round", "row", "question", "observed_behavior", "grade")

_ID = re.compile(r"^r[0-9]+-[0-9]{2}$")


@dataclass
class Problem:
    """One malformed record. Fatal problems fail the gate."""

    case_id: str
    field: str
    message: str
    fatal: bool = True

    def __str__(self) -> str:
        return f"[{self.case_id}] {self.field}: {self.message}"


@dataclass
class QACase:
    case_id: str
    round: int
    row: int
    question: str
    language: str
    canonical_intent: str
    expected_behavior: str
    observed_behavior: str
    grade: str
    ungraded_reason: str | None = None
    equivalence_group: str | None = None
    duplicate_of: str | None = None
    operational: bool = False
    repeats: int = 1
    protections: list[str] = field(default_factory=list)

    @property
    def graded(self) -> bool:
        return self.grade != "ungraded"


@dataclass
class Report:
    cases: list[QACase]
    problems: list[Problem]
    reconciliation: dict

    @property
    def ok(self) -> bool:
        return not any(p.fatal for p in self.problems)

    @property
    def graded(self) -> list[QACase]:
        return [c for c in self.cases if c.graded]

    def totals(self) -> dict:
        """Grade counts over the graded rows, plus the row counts per round.

        Tolerant of an unrecognised grade — `validate()` has already recorded
        that as a fatal problem, and a counter that raised here would stop the
        gate before it could print the rest of what is wrong with the file.
        """
        counts = {grade: 0 for grade in GRADES}
        for case in self.cases:
            if case.grade in counts:
                counts[case.grade] += 1
            else:
                counts["unknown"] = counts.get("unknown", 0) + 1
        rounds: dict[int, int] = {}
        for case in self.cases:
            rounds[case.round] = rounds.get(case.round, 0) + 1
        return {
            "correct": counts["correct"],
            "incomplete": counts["incomplete"],
            "wrong": counts["wrong"],
            "ungraded": counts["ungraded"],
            "graded_rows": len(self.graded),
            "rows": len(self.cases),
            "rows_per_round": dict(sorted(rounds.items())),
        }

    def equivalence_groups(self) -> dict[str, list[str]]:
        groups: dict[str, list[str]] = {}
        for case in self.cases:
            if case.equivalence_group:
                groups.setdefault(case.equivalence_group, []).append(case.case_id)
        return groups


def load_document(path: Path | None = None) -> dict:
    """Read the observations file. A missing file is an error, not an empty set.

    Silently returning `{}` would let the gate pass on a deleted fixture, which
    is the one failure mode a frozen record cannot tolerate.
    """
    import yaml  # noqa: PLC0415 — optional dep, only needed when reading the file

    target = path or OBSERVATIONS_PATH
    data = yaml.safe_load(target.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"{target} must be a mapping with a `cases:` list")
    return data


def parse(record: dict) -> tuple[QACase | None, list[Problem]]:
    """One record -> a QACase, collecting structural problems."""
    cid = str(record.get("case_id") or "<no id>")
    missing = [
        Problem(cid, f, "required field is missing")
        for f in REQUIRED_FIELDS
        if record.get(f) in (None, "")
    ]
    if missing:
        return None, missing
    known = set(QACase.__dataclass_fields__)
    unknown = [
        Problem(cid, key, "unknown field — a typo here would be silently ignored")
        for key in record
        if key not in known
    ]
    if unknown:
        return None, unknown
    try:
        case = QACase(**{k: v for k, v in record.items() if k in known})
    except TypeError as exc:
        return None, [Problem(cid, "record", f"cannot be parsed: {exc}")]
    return case, []


def validate(case: QACase) -> list[Problem]:
    """Every rule one record must satisfy on its own."""
    out: list[Problem] = []

    def bad(field_name: str, message: str) -> None:
        out.append(Problem(case.case_id, field_name, message))

    if not _ID.match(case.case_id):
        bad("case_id", "must look like r<round>-<row>, e.g. r2-07")
    if not isinstance(case.round, int) or case.round < 1:
        bad("round", "must be a positive integer")
    if not isinstance(case.row, int) or case.row < 1:
        bad("row", "must be a positive integer")
    if case.language not in LANGUAGES:
        bad("language", f"must be one of {list(LANGUAGES)}")
    if case.grade not in GRADES:
        bad("grade", f"must be one of {list(GRADES)}")
    # The rule this file exists for: a row with no answer-quality grade has to
    # say why, or "ungraded" becomes where failures go to be forgotten.
    if case.grade == "ungraded" and not (case.ungraded_reason or "").strip():
        bad("ungraded_reason", "an ungraded case must state why it has no grade")
    if case.grade != "ungraded" and case.ungraded_reason:
        bad("ungraded_reason", "only an ungraded case may carry a reason")
    if case.repeats < 1:
        bad("repeats", "must be at least 1")
    if case.duplicate_of == case.case_id:
        bad("duplicate_of", "a case cannot be a duplicate of itself")
    return out


def frozen_digest(cases: list[QACase]) -> str:
    """SHA-256 over the historical fields only, in case-id order.

    Whitespace inside a folded YAML scalar is normalized first so that
    re-wrapping a long line in the file — which changes no observation — does
    not invalidate the digest, while changing a single word does.
    """
    parts = []
    for case in sorted(cases, key=lambda c: c.case_id):
        for name in FROZEN_FIELDS:
            value = " ".join(str(getattr(case, name)).split())
            parts.append(f"{name}={value}")
    return hashlib.sha256("\n".join(parts).encode("utf-8")).hexdigest()


def recorded_digest(path: Path | None = None) -> str | None:
    """The digest committed alongside the observations, or None if unrecorded."""
    target = path or DIGEST_PATH
    try:
        return target.read_text(encoding="utf-8").split()[0].strip()
    except (OSError, IndexError):
        return None


def load_and_validate(path: Path | None = None) -> Report:
    """Parse and check the whole observation set."""
    document = load_document(path)
    records = document.get("cases")
    if not isinstance(records, list) or not records:
        return Report(
            cases=[],
            problems=[Problem("<file>", "cases", "must be a non-empty list")],
            reconciliation=document.get("reconciliation") or {},
        )

    cases: list[QACase] = []
    problems: list[Problem] = []
    seen_ids: set[str] = set()
    seen_rows: set[tuple[int, int]] = set()

    for record in records:
        if not isinstance(record, dict):
            problems.append(Problem("<file>", "cases", "every case must be a mapping"))
            continue
        case, structural = parse(record)
        if case is None:
            problems.extend(structural)
            continue
        if case.case_id in seen_ids:
            problems.append(Problem(case.case_id, "case_id", "duplicate case id"))
            continue
        seen_ids.add(case.case_id)
        # A (round, row) pair addresses one row of the source report. Two cases
        # claiming the same one means a row was transcribed twice, which is the
        # miscount this normalization exists to remove.
        if (case.round, case.row) in seen_rows:
            problems.append(Problem(
                case.case_id, "row",
                f"round {case.round} row {case.row} is already claimed by another case",
            ))
        seen_rows.add((case.round, case.row))
        problems.extend(validate(case))
        cases.append(case)

    known_ids = {c.case_id for c in cases}
    for case in cases:
        if case.duplicate_of and case.duplicate_of not in known_ids:
            problems.append(Problem(
                case.case_id, "duplicate_of",
                f"references unknown case {case.duplicate_of!r}",
            ))

    # A wording variant is only a variant if it means the same thing. Two cases
    # in one equivalence group with different canonical intents would make the
    # Phase 3 equivalence test assert something false.
    groups: dict[str, set[str]] = {}
    for case in cases:
        if case.equivalence_group:
            groups.setdefault(case.equivalence_group, set()).add(case.canonical_intent)
    for group, intents in groups.items():
        if len(intents) > 1:
            problems.append(Problem(
                group, "equivalence_group",
                f"members disagree on canonical_intent: {sorted(intents)}",
            ))

    report = Report(cases=cases, problems=problems,
                    reconciliation=document.get("reconciliation") or {})
    problems.extend(_check_reconciliation(report))
    return report


def _check_reconciliation(report: Report) -> list[Problem]:
    """The recorded source totals must still describe the records.

    This is the guard against the failure the source document already has: a
    summary that no longer matches its own rows. If someone regrades a case or
    deletes one, the totals stop matching and the gate says so.
    """
    recon = report.reconciliation
    if not recon:
        return [Problem("<file>", "reconciliation", "missing — the source totals "
                                                    "must be recorded to be checked")]
    out: list[Problem] = []
    totals = report.totals()
    stated = recon.get("table_totals") or {}
    for grade in ("correct", "incomplete", "wrong"):
        if grade in stated and stated[grade] != totals[grade]:
            out.append(Problem(
                "<file>", f"reconciliation.table_totals.{grade}",
                f"source tables list {stated[grade]}, records hold {totals[grade]}",
            ))
    if "graded_rows" in recon and recon["graded_rows"] != totals["graded_rows"]:
        out.append(Problem(
            "<file>", "reconciliation.graded_rows",
            f"source lists {recon['graded_rows']}, records hold {totals['graded_rows']}",
        ))
    if "ungraded_rows" in recon and recon["ungraded_rows"] != totals["ungraded"]:
        out.append(Problem(
            "<file>", "reconciliation.ungraded_rows",
            f"source lists {recon['ungraded_rows']}, records hold {totals['ungraded']}",
        ))
    for key, expected_round in (("table_rows_round1", 1), ("table_rows_round2", 2)):
        if key in recon:
            actual = totals["rows_per_round"].get(expected_round, 0)
            if recon[key] != actual:
                out.append(Problem(
                    "<file>", f"reconciliation.{key}",
                    f"source lists {recon[key]} rows, records hold {actual}",
                ))
    return out
