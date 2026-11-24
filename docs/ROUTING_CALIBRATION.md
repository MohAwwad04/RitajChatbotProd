# Routing calibration — navigation-only mode

How the page-routing settings were chosen on 24 Nov 2026, the numbers they
produced, and how to redo it. Evaluation sets and scripts are in
`data/eval/routing/`.

## Why

Asked in their own words, students reached the right Ritaj page for **5 of 34**
held-out phrasings. Recall was not the problem: the right route note ranked
first for 27 of 36 dev phrasings. Three filters in series rejected it:

1. **A route-word gate.** A question without "where/find/open/وين/كيف/افتح…"
   never reached retrieval ("i want to drop a course").
2. **A 0.5 reranker floor.** The cross-encoder scores short student phrasings
   against the English route notes far below 0.5: Arabic ≈ 0.001–0.08, English
   mostly 0.05–0.5.
3. **The language penalty.** Route notes are English-only, because they record
   Ritaj's English menu labels, so every Arabic question lost 0.5 more.

The exact-word topic check also rejected ordinary vocabulary ("drop" for
Withdraw, «انسحب», «شكوى»), and rejected pages sharing words with another page
("final exam").

## What changed

| Change | Kind |
|---|---|
| Route notes exempt from the language penalty (`retrieve._language_penalty`) | Policy: a route note has no other-language twin to prefer |
| Route intents in `data/query_intents.yaml` (`route:` field). A route question is also searched in its English menu wording. | Vocabulary: from each route note's reviewed "Related searches" and the dev phrasings only |
| A route intent agreeing with retrieval's top note substitutes for the exact-word topic check (`navigation._intent_agrees`) | Two independent signals; still registry-only |
| A recognised intent for a *different* need blocks a page (`navigation._intent_conflicts`). «نسيت كلمه المرور» never opens Change Password. | Safety |
| Scope guard declines someone else's records (`guardrails._THIRD_PARTY`) | Privacy |
| `password-recovery` and `route-change-password` patterns accept «كلمه مرور» without the article | Pattern bug |
| `nav_min_relevance` = **0.05** and `nav_require_route_words` = **0** (`runtime_config`) | Selected on dev, below |

## How the two settings were selected

The candidate grid was fixed before any score was computed:

- route-word gate: on / off
- floor: {0.5, 0.3, 0.2, 0.1, 0.05, 0.02, 0.01}
- topic check: on / off
- which candidate is offered: the reranker's top / recall's top

That is 56 settings. The selection rule, on `dev.json` only: **0 wrong pages
on negatives, at most 1 wrong page in total (≤ 2%), then most right; ties go to
the more conservative setting.**

`features.py` extracts each query's signals once from the real pipeline.
`simulate.py` replays the decision rule for every setting. **Instrument check:**
the simulator reproduces the app exactly: 7/36 at the old settings, and 58/66 on
dev and 33/44 on held-out at the selected ones.

## Results

| Set | Deployed code (5e0da8d) | Selected settings |
|---|---|---|
| **Held-out positives** (34, unseen until scored) | 5/34 | **23/34** (AR 12/17, EN 11/17) |
| Held-out negatives (10; no Ritaj page, must stay on Site Map) | 10/10 | 10/10 |
| **Held-out wrong pages** | 0 | **0** |
| Dev positives (36) | 7/36 | 28/36 |
| Dev negatives (30) | 30/30 | 30/30 |
| Registry phrasings (32) | 32/32 | 32/32 |
| Follow-up conversations (12, `followup_heldout.json`) | 4/12 | 12/12 |

- **Baselines.** Always answering Site Map scores 10/44 on held-out: the
  negatives right, every positive wrong. The target is not constant (34
  positives over 20 pages).
- **Oracle.** The best setting chosen by peeking at held-out scores 34/44,
  against 33/44 selected on dev. **The leakage gap is 1 row.**
- **How sure.** The held-out set was written by the same person who wrote the
  route intents, before writing them and without looking at its results. That
  is still not an independent test. n=34 positives gives a 95% Wilson interval
  of about 51–81% around 68%. Treat the rate as suggestive until it is measured
  on real student questions.
- **The follow-up conversations** were seen in an earlier change (follow-up
  handling) but never used to tune routing.

## Known limitations

- **Collision with `admission-apply`.** «بدي اقدم شكوى» and «بدي اقدم على منحة»
  fire both admission-apply («بدي … اقدم») and their route intent, and two
  matches resolve to none. Pinned as `xfail` in
  `tests/test_routing_coverage.py`. Fixing it after the held-out set was scored
  would make that score stale, so it waits for the next round with a fresh
  held-out set.
- **Declined by design, so no page.** "add a course to my registration" (a
  transaction) and «كم علي رسوم» (a personal-balance value).
- **"Drop" vs "withdraw."** "drop a course" stays with course registration
  (add/drop); withdrawing after the add/drop period is the W Request page. A
  student saying "drop" late in term may want the other page.

## Redo it

1. Write a **new** held-out set first and hash it. Never reuse one that has been
   scored.
2. Extract features for dev:
   ```bash
   NAVIGATION_ONLY=1 QDRANT_MODE=embedded QDRANT_PATH=/tmp/q PYTHONPATH=src \
     python data/eval/routing/features.py data/eval/routing dev
   ```
3. Select a setting with `simulate.py`, using the same rule as above.
4. Set the defaults in `runtime_config`.
5. Run `app_eval.py` end to end, on dev and then on the new held-out set, once.
   Report the oracle gap.

Production also runs against Qdrant Cloud, not the embedded store used here.
The vectors and payloads are identical (see the `b8ff375` commit message), but
re-check the live numbers after a deploy.
