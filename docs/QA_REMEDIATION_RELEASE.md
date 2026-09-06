# QA remediation — release sequence and rollback

Phase 7 of `RITAJ_QA_FIX_PLAN.md`, written as commands rather than intentions.

Read this with `HANDBOOK.md` §6 (release) open. It does not replace the release
checklist; it is the extra sequence the QA remediation adds, and the order in it
is load-bearing — each step is reversible on its own, and that is the property
being bought.

## What is already true, before any of this runs

The model-free half of the remediation is landed and gated. Layers 2 and 3
(retrieval against an approved corpus, and full answer/grounding in staging)
**cannot run**, because no Ritaj source has been approved. Every step below that
depends on a corpus is marked **BLOCKED** and names the human action that
unblocks it.

    python scripts/check_qa_cases.py        # QA set normalized, complete, frozen
    python scripts/check_query_intents.py   # every intent can fire; aliases labelled
    python scripts/check_client_parity.py   # server + extension + portal agree
    python scripts/check_corpus_policy.py   # passes VACUOUSLY — see below
    pytest -q                               # model-free suite

`check_corpus_policy.py` passes *vacuously* today: zero approved records, zero
published chunks. It is not evidence of anything, and it says so in its own
output. `--release` exits 1 on exactly that state, which is correct.

## 0 — Record where you are standing

    git tag -a qa-remediation-pre -m "before the QA remediation release"
    python -c "import sys; sys.path.insert(0,'src'); from ritaj import corpus; print(corpus.current_version(), corpus.previous_version())"
    python scripts/verify_qdrant_remote.py     # prints the live alias target

Write the alias target down somewhere that is not this repository. It is the
rollback for the corpus layer, and a rollback you have to reconstruct under
pressure is not a rollback.

## 1 — Land the model-free fixes with the old corpus disabled

Already done in the working tree:

* `data/corpus/CURRENT` names no version. The artifact `unverified-2026-08-20`
  is still on disk, and `data/corpus/PREVIOUS` names it.
* `REQUIRE_VERIFIED_CORPUS` (default on, refused off in production) blocks any
  artifact whose manifest says `verified: false`.
* Factual chat answers `NO_CORPUS`; navigation, product facts, scope refusals
  and the no-sources abstention all still work.

Gates to run before deploying code:

    pytest -q
    node --test chrome-extension/links.test.mjs chrome-extension/navigation.test.mjs chrome-extension/transport.test.mjs
    node scripts/e2e_extension.mjs
    (cd ritaj-student-portal && npm run lint && npm run build)
    for gate in qa_cases query_intents client_parity corpus_policy navigation extension privacy error_messages; do
      python "scripts/check_${gate}.py" || echo "FAILED: $gate"
    done
    python scripts/eval_release.py

## 2 — Build the approved corpus  **BLOCKED**

Unblocked by: a human acquiring the pages. `ritaj.birzeit.edu` answers 403 to
every automated request and that challenge must not be bypassed, so acquisition
is a reviewer saving the public page while signed out, or an export from the
owning office. See `cowork_ritaj/INTAKE.md` and `data/sources.yaml` — the six
candidate records added by this remediation each name the QA case riding on it.

When snapshots exist:

    python scripts/refresh_sources.py --record <id> --file <snapshot>
    python scripts/check_corpus_policy.py --release      # must pass NON-vacuously
    python scripts/build_index.py --publish
    python scripts/check_corpus_policy.py --release

The `--release` form is the one that matters. It exits 1 when the check
validated nothing, which is the difference between "everything passed" and
"there was nothing to check".

## 3 — Run the QA set in staging  **BLOCKED on step 2**

No production quota is spent on tuning. Staging gets its own budget:

    LLM_DAILY_NEURON_BUDGET=<staging allowance> python scripts/eval_release.py --gate

Then the normalized QA set, in both languages, against the staging deployment.
Record the run as a NEW file under `data/qa/runs/` — `data/qa/observations.yaml`
is history and `scripts/check_qa_cases.py` fails if it is edited.

A run file references case ids and carries its own results:

```yaml
run: 2026-09-01-staging
target: https://<staging>
corpus_version: ritaj_<version>
results:
  - case_id: r2-07
    outcome: correct
    retrieved_source: registration-instructions-ar
    note: same source as r2-08, which is the point
```

Acceptance, from the plan's final gates:

* 100% of cited and opened URLs on exact host `ritaj.birzeit.edu`;
* 0 placeholder or unapproved chunks in the serving collection;
* 100% pass on the cases whose sources exist;
* a precise, expected abstention for every case with no approved source
  (today that is r1-04, r1-05 and r1-10 — Computer Engineering tuition, its
  exact plan hours, and the campus gate count);
* 0 stale-answer carry-over on 429/503/timeout/abort;
* 0 unsupported numeric claims and 0 fabricated citations;
* retrieval equivalence passes for every AR/EN wording variant;
* portal and extension capability/error/navigation parity passes.

## 4 — Move the staging alias, then smoke-test

    python scripts/build_index.py --publish --alias-only    # alias -> new collection
    # then ask, in both languages, at minimum:
    #   من أنت؟ / Who are you?              (deterministic, must not touch the corpus)
    #   كيف اسجل ببيرزيت؟ / How do I register at Birzeit University?
    #   نسيت كلمة مرور ريتاج ماذا أفعل؟
    #   كم قسط هندسة الحاسوب؟               (must ABSTAIN, precisely)

## 5 — Deploy code, then move the production alias

Code first, alias second. The code refuses an unverified corpus, so deploying it
against the old alias is safe; the reverse order would briefly serve a new
corpus to old code.

    python scripts/deploy_space.py            # refuses a prod deploy that fails its health check
    # verify /ready reports the new code and the OLD corpus, then:
    python scripts/build_index.py --publish --alias-only

Start with maintainers. Then a small student pilot. Not the cohort.

## 6 — Watch these, in this order of alarm

| Signal | Where | Acts on |
|---|---|---|
| unsupported-number rate | `grounding.evidence` in the chat log | any non-zero value is a stop |
| wrong-source rate | staging QA re-run | corpus rollback |
| abstention rate | `verdict=abstained` | corpus coverage, not thresholds |
| quota consumption | `/admin/usage` → `neurons_used`, `calls_in_flight` | budget config |
| error-code distribution | protected log, by `request_id` | code rollback |
| latency p95 | `/ready` timings | capacity |

An abstention-rate spike is **not** a reason to lower `min_relevance`. Lowering
the floor to make abstentions go away is how the QA round's confident wrong
answers were produced in the first place.

## Rollback — independent by layer

Each of these is one action, and none of them requires the others.

| What went wrong | Action | Reverses |
|---|---|---|
| Bad corpus | point the Qdrant alias at the previous collection | answers only |
| Bad destination | `enabled: false` in `data/navigation.yaml`, redeploy | one button; clients re-validate independently anyway |
| Bad code | deploy the previous tag, leave the alias alone | behaviour only |
| Provider/quota incident | unset `LLM_API_KEY` or set `LLM_DAILY_NEURON_BUDGET=1` | generation only — product facts, refusals and the page finder keep working |

### Rehearse them before the release, not during

The plan requires that both rollbacks have been *rehearsed*. Rehearsal means
performed, not written down.

    # Corpus rollback rehearsal (staging):
    #   1. note the current alias target
    #   2. move the alias to the previous collection
    #   3. confirm /ready reports the previous corpus version
    #   4. move it back
    #
    # Code rollback rehearsal (staging):
    #   1. deploy the previous tag
    #   2. confirm /ready reports it and the corpus alias is untouched
    #   3. redeploy the current tag

Record the date each was performed in `docs/OPERATIONS.md`. `check_operations.py`
parses that file; an unrehearsed rollback is a release blocker there, and this
document does not override it.

## What is implemented but UNMEASURED

Stated separately from what is blocked, because the difference matters: these
are shipped, unit-tested mechanisms whose effect on real answers nobody has
measured, and they must not be described as fixes until step 3 runs.

* **Retrieval equivalence.** The intent layer is deterministic and tested, and a
  probe against the development corpus
  (`data/qa/runs/2026-08-25-dev-corpus-retrieval-probe.yaml`) unified one of the
  two equivalence groups and left the other split between two admission
  documents. That corpus is not the release corpus, n = 6 questions, and the
  live failure (r2-01 and r2-07 abstaining) does not reproduce on it at all.
  Re-run `scripts/probe_retrieval_equivalence.py` against the approved corpus
  before claiming the group is fixed.
* **The evidence gate's false-refusal rate.** `evidence.py` withholds any answer
  whose figure is not in a cited source. It is tested against fixtures; how
  often it refuses a *correct* answer over a real corpus is unknown, and the
  fixtures cannot tell you — they were written alongside the code.
* **`needs_condense` accuracy.** It skips the rewrite call for self-contained
  turns, which is most of them. Its misses (a referential follow-up it judged
  standalone) show up as a wrong retrieval, not as an error, so they are
  invisible without a conversation set nobody has collected.

## What this sequence does NOT cover

Stated so it is not mistaken for covered:

* **Acquisition.** Nothing here obtains a Ritaj page. That is a human with a
  browser, signed out, or an export from the owning office.
* **Computer Engineering tuition, exact plan hours, and the campus gate count.**
  No stable current public Ritaj source has been confirmed for any of them. The
  release ships an abstention for all three, and the abstention is the correct
  behaviour, not a gap to be filled by inference.
* **Credential rotation.** The Cloudflare, Hugging Face and Qdrant credentials
  still need rotating (HANDBOOK §10). Independent of this remediation, and still
  blocking.
