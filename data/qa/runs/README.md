# QA runs — results, kept separate from history

`data/qa/observations.yaml` is the frozen record of what the live assistant did
on 2026-08-24. It is never edited to reflect a fix: `scripts/check_qa_cases.py`
hashes the historical fields and fails the build if they change.

A fix is recorded by adding a file here instead. One file per run, named for the
date and the target, referencing the case ids from the observation set:

```yaml
run: 2026-09-01-staging
target: https://<staging host>
corpus_version: ritaj_<version>
client: portal
note: first run after the approved corpus was published
results:
  - case_id: r2-07
    outcome: correct          # correct | incomplete | wrong | abstained | error
    retrieved_source: registration-instructions-ar
    note: >-
      Same source as r2-08. That is the whole point of the case: the two
      phrasings split four ways in the original round.
  - case_id: r1-04
    outcome: abstained
    note: >-
      Expected. No approved Ritaj source states Computer Engineering tuition,
      so the correct outcome is a precise abstention, not an answer.
```

Two things worth being explicit about when writing one:

* **An abstention can be the passing outcome.** Three cases (r1-04, r1-05,
  r1-10) have no approved source and must abstain. Recording those as failures
  would create pressure to answer them, which is how the original round got its
  confident wrong answers.
* **Record the run that happened**, including a partial one. The original round
  stopped halfway because the daily budget ran out (r2-10), and that fact is
  more useful than a tidy table would have been.
