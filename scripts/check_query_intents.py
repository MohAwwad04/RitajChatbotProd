#!/usr/bin/env python3
"""CI gate: the query-intent file is well-formed and its patterns can fire.

The failure this exists for is silent. Intent patterns are matched over
`arabic.normalize_light(question)`, which folds ة→ه, أ/إ/آ→ا, ى→ي, ئ→ي and ؤ→و
before anything is compared. A pattern written in ordinary orthography —
«وثائق», «المستوى», «ابغى» — is therefore matched against text where those
characters no longer exist, and it can never match. Nothing errors. The intent
simply stops being reachable, and the only symptom is the QA failure the file
was written to fix, still failing.

Three of the five intents shipped with exactly that bug on the first draft.

Checks:

  1. every Arabic literal in a pattern is already in normalized form;
  2. every pattern compiles;
  3. every intent has a canonical query in both languages, and an id;
  4. no two intents fire on the same reviewed example (that would resolve to
     None and disable both);
  5. every `observed` alias names the input it came from, and every alias
     declares a kind;
  6. the intents named by the QA case set all exist.

Exit 0 = clean. Exit 1 = a human has to look.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from ritaj import arabic, intent, qa_cases  # noqa: E402

# Arabic runs inside a regex, excluding the characters that are regex syntax.
_ARABIC_RUN = re.compile(r"[؀-ۿ]+")


def check_patterns_are_normalized() -> int:
    errors = 0
    checked = 0
    for record in intent.intents():
        for name in ("patterns_ar", "patterns_en", "excludes_ar", "excludes_en"):
            for pattern in getattr(record, name):
                for run in _ARABIC_RUN.findall(pattern.pattern):
                    checked += 1
                    folded = arabic.normalize_light(run)
                    if folded != run:
                        print(f"  ERROR [{record.id}] {name}: {run!r} can never match — "
                              f"normalization folds the text to {folded!r}. "
                              f"Write the pattern as {folded!r}.")
                        errors += 1
    if not errors:
        print(f"  patterns OK — {checked} Arabic literal(s), all in normalized form")
    return errors


def check_intents_are_complete() -> int:
    errors = 0
    for record in intent.intents():
        if not re.fullmatch(r"[a-z0-9][a-z0-9-]{2,63}", record.id):
            print(f"  ERROR [{record.id}] id must be lowercase kebab-case")
            errors += 1
        if not record.canonical_ar or not record.canonical_en:
            print(f"  ERROR [{record.id}] needs a canonical query in BOTH languages — "
                  "an intent that only widens recall in one is an intent that only "
                  "works for half the students")
            errors += 1
        if not (record.patterns_ar or record.patterns_en):
            print(f"  ERROR [{record.id}] has no patterns and can never fire")
            errors += 1
    if not errors:
        print(f"  intents OK — {len(intent.intents())} intent(s), each with patterns "
              "and a canonical query in both languages")
    return errors


def check_intents_do_not_collide() -> int:
    """Two intents firing on one question resolves to None and disables both.

    Exercised against the QA questions, which are the only real student input
    this project has.
    """
    report = qa_cases.load_and_validate()
    errors = 0
    for case in report.cases:
        normalized = intent.apply_aliases(case.question)
        hits = [i.id for i in intent.intents() if i.matches(normalized)]
        if len(hits) > 1:
            print(f"  ERROR {case.case_id} matches {hits} — ambiguous, so it resolves "
                  "to no intent at all and neither canonical query is searched")
            errors += 1
    if not errors:
        print(f"  no collisions over {len(report.cases)} QA question(s)")
    return errors


def check_aliases_are_labelled() -> int:
    errors = 0
    dialect = observed = 0
    for alias in intent.aliases():
        if alias.kind == "dialect":
            dialect += 1
        elif alias.kind == "observed":
            observed += 1
            if not alias.seen_in:
                print(f"  ERROR alias {alias.source!r} is `observed` but does not say "
                      "which input it came from — an alias fitted to one case must "
                      "be readable as exactly that")
                errors += 1
        else:
            print(f"  ERROR alias {alias.source!r} has kind {alias.kind!r}; "
                  "must be `dialect` (generalises) or `observed` (does not)")
            errors += 1
        if not alias.target:
            print(f"  ERROR alias {alias.source!r} rewrites to nothing")
            errors += 1
    if not errors:
        print(f"  aliases OK — {dialect} dialect form(s) that generalise, "
              f"{observed} observed misspelling(s) that do not")
        print("  note: the observed entries are fitted to input already seen. They "
              "are NOT evidence that unseen misspellings are handled.")
    return errors


def check_qa_intents_exist() -> int:
    """Every canonical intent the QA set names must be reachable."""
    report = qa_cases.load_and_validate()
    known = {i.id for i in intent.intents()}
    # Only the intents the equivalence groups depend on. The rest of the QA set
    # is deliberately outside this layer (product facts, out-of-scope refusals).
    needed = {c.canonical_intent for c in report.cases if c.equivalence_group}
    errors = 0
    for name in sorted(needed - known):
        print(f"  ERROR the QA set has an equivalence group for {name!r}, "
              "which no intent implements")
        errors += 1
    if not errors:
        print(f"  QA coverage OK — every grouped intent ({sorted(needed)}) is implemented")
    return errors


def main() -> None:
    print("Query-intent registry\n")
    errors = check_intents_are_complete()
    print("\nArabic pattern normalization\n")
    errors += check_patterns_are_normalized()
    print("\nIntent collisions\n")
    errors += check_intents_do_not_collide()
    print("\nReviewed aliases\n")
    errors += check_aliases_are_labelled()
    print("\nQA equivalence coverage\n")
    errors += check_qa_intents_exist()
    print()
    if errors:
        sys.exit(f"FAILED: {errors} problem(s).")
    print("OK — every intent can fire, none collide, and every alias says what it is.")


if __name__ == "__main__":
    main()
