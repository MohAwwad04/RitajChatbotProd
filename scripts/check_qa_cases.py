#!/usr/bin/env python3
"""CI gate: the QA observation set is well-formed, complete and unrewritten.

One command that reports the same totals as the source rows, and refuses:

  * a malformed record (missing field, unknown field, bad grade or language);
  * a duplicate case id, or two cases claiming the same source row;
  * an ungraded case with no stated reason;
  * a `duplicate_of` pointing at a case that does not exist;
  * an equivalence group whose members disagree about what they mean;
  * totals that have drifted from the source report's tables;
  * an edited observation — the frozen digest is checked against
    data/qa/observations.sha256.

It also prints the discrepancy inside the source report itself (its prose
summaries count one fewer `correct` than its tables list) rather than resolving
it silently, because that discrepancy is a finding about the QA pass and not a
transcription error to tidy away.

Usage:
    python scripts/check_qa_cases.py
    python scripts/check_qa_cases.py --record   # (re)write the frozen digest
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from ritaj import qa_cases  # noqa: E402


def _print_totals(report: qa_cases.Report) -> None:
    totals = report.totals()
    print(f"records: {totals['rows']} row(s) — "
          + ", ".join(f"round {r}: {n}" for r, n in totals["rows_per_round"].items()))
    print(f"graded:  {totals['graded_rows']} — "
          f"{totals['correct']} correct, {totals['incomplete']} incomplete, "
          f"{totals['wrong']} wrong")
    print(f"ungraded: {totals['ungraded']} (operational; each states its reason)")

    groups = report.equivalence_groups()
    if groups:
        print("\nequivalence groups (must retrieve one intent):")
        for name, members in sorted(groups.items()):
            print(f"  {name}: {', '.join(sorted(members))}")

    duplicates = [(c.case_id, c.duplicate_of) for c in report.cases if c.duplicate_of]
    if duplicates:
        print("\nmarked duplicates (kept, never removed):")
        for cid, of in duplicates:
            print(f"  {cid} repeats {of}")
    repeated = [c for c in report.cases if c.repeats > 1]
    for case in repeated:
        print(f"  {case.case_id} was sent {case.repeats}x in one round")


def _print_source_discrepancy(report: qa_cases.Report) -> None:
    recon = report.reconciliation
    claimed = recon.get("claimed_totals") or {}
    tables = recon.get("table_totals") or {}
    if not claimed or not tables:
        return
    print("\nsource report, prose vs. tables (recorded, not resolved):")
    print(f"  tables list  {tables} over {recon.get('graded_rows')} graded row(s)")
    print(f"  prose claims {claimed} over {recon.get('claimed_graded_rows')} graded row(s)")
    note = recon.get("unresolved_duplicate_claim")
    if note:
        print(f"  unresolved: {' '.join(str(note).split())}")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--record", action="store_true",
                    help="write the current frozen digest to data/qa/observations.sha256")
    args = ap.parse_args()

    print("QA observation set\n")
    report = qa_cases.load_and_validate()

    fatal = [p for p in report.problems if p.fatal]
    warnings = [p for p in report.problems if not p.fatal]
    for problem in fatal:
        print(f"  ERROR {problem}")
    for problem in warnings:
        print(f"  warn  {problem}")
    if fatal or warnings:
        print()

    _print_totals(report)
    _print_source_discrepancy(report)

    digest = qa_cases.frozen_digest(report.cases)
    recorded = qa_cases.recorded_digest()

    if args.record:
        qa_cases.DIGEST_PATH.write_text(
            f"{digest}  # frozen fields: "
            + ", ".join(qa_cases.FROZEN_FIELDS) + "\n",
            encoding="utf-8",
        )
        print(f"\nrecorded frozen digest {digest[:16]}… "
              f"to {qa_cases.DIGEST_PATH.relative_to(ROOT)}")
        return

    print(f"\nfrozen digest: {digest[:16]}…")
    if recorded is None:
        print("  ERROR no digest recorded — run with --record once, and commit "
              "the file, so history cannot be edited unnoticed")
        fatal.append(True)  # type: ignore[arg-type]
    elif recorded != digest:
        print(f"  ERROR observations have been EDITED (recorded {recorded[:16]}…).\n"
              "        This file is history. Record a fix by adding a run under\n"
              "        data/qa/runs/, not by changing what was observed. If the\n"
              "        original transcription was genuinely wrong, correct it and\n"
              "        re-record the digest in the same commit, with the reason\n"
              "        in the commit message.")
        fatal.append(True)  # type: ignore[arg-type]
    else:
        print("  matches the recorded digest — observations are unedited")

    if fatal:
        sys.exit(f"\nFAILED: {len(fatal)} problem(s).")
    print(f"\nOK — {len(report.cases)} case(s) parsed, totals match the source tables.")


if __name__ == "__main__":
    main()
