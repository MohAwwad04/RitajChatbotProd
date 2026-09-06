# Ritaj Assistant QA remediation plan

Status: implementation plan only  
Prepared: 2026-08-24  
Scope: `ritaj.birzeit.edu` public content only

## Outcome

Replace the live unverified corpus with an approved, versioned Ritaj-only corpus; make equivalent Arabic and English questions retrieve the same intent; answer identity and other product facts deterministically; and make quota/error states incapable of displaying a stale or unrelated answer.

The repair is complete only when every listed QA case has a stable expected outcome, every factual answer cites an approved `https://ritaj.birzeit.edu/...` snapshot, and the previous code/corpus can be restored independently.

## Current evidence

- Live deployment: `https://mohawwad04-ritaj-rag.hf.space`
- `GET /live`: HTTP 200, process state `ready`.
- `GET /ready`: HTTP 200, 92 chunks, corpus `unverified-2026-08-20`, `verified: false`.
- `GET /capabilities`: retrieval ready; generation not ready because the daily provider-call cap is exhausted; four reviewed Ritaj navigation destinations remain available.
- `POST /v2/chat`: HTTP 429, stable code `LLM_BUDGET_EXHAUSTED`.
- Local baseline: 416 backend tests pass, 29 extension tests pass, portal production build passes.
- The current live corpus has zero approved source documents and contains off-domain/placeholder material. It must not be tuned or promoted into the release corpus.

## Non-negotiable constraints

1. The product answers only Ritaj questions. Knowledge, citations, and student-facing navigation stay on the exact host `ritaj.birzeit.edu`; the separately hosted API is infrastructure, not an answer source or student destination.
2. Never ingest a signed-in page, student record, cookie, password, or personal data.
3. Do not hard-code changing facts such as fees, program hours, campus gates, or dates.
4. Do not make the LLM choose or invent a URL.
5. Do not rebuild or delete the live Qdrant collection in place. Publish a new version, verify it, then move the alias atomically.
6. A missing or conflicting Ritaj source must produce a precise abstention, not an answer from model memory.

## Phase 0 — normalize the QA baseline

The Markdown report is internally inconsistent. It lists 12 graded rows in round 1 and 9 in round 2 (21 graded rows: 11 correct, 6 incomplete, 4 wrong), plus one ungraded quota failure. Its summaries report 20 graded rows (10/6/4) and say a round-1 item is duplicated without clearly identifying the duplicate.

Actions:

- Convert every observation to a structured record with `case_id`, `round`, `question`, `language`, `canonical_intent`, `expected_behavior`, `observed_behavior`, and `grade`.
- Mark duplicates explicitly instead of removing them silently; keep wording variants as separate retrieval cases.
- Add the quota failure as an operational case even though it has no answer-quality grade.
- Freeze the original observations; fixes add new run results rather than overwriting history.

Exit gate:

- One command reports the same totals as the source rows and refuses malformed, duplicate-ID, or ungraded-without-reason cases.

## Phase 1 — restore Ritaj-only trust before improving answers

The current live answers cannot be made release-quality by tuning retrieval because their corpus is deliberately unverified.

Actions:

- Disable or replace `unverified-2026-08-20` before the student release. Until a verified corpus exists, factual chat must return `NO_CORPUS`; navigation remains available.
- Acquire public Ritaj pages through a signed-out human save or an authorized content-owner export. Never bypass the site's 403 automation challenge.
- For every source, record canonical Ritaj URL, snapshot path, fetch time, language, refresh interval, effective dates, SHA-256, named approver, and owner.
- Reject placeholder markers, content with personal data, changed-after-approval checksums, duplicate content, and instruction-override text.
- Make citation links use the same canonical URL stored in chunk metadata. Remove the broken filename-key join in `data/links.yaml`, or remove the second map entirely when metadata already contains the approved URL.
- Narrow the extension citation policy to exact host `ritaj.birzeit.edu`. Keep citation and navigation validation as separate policies: citations may cover approved public Ritaj pages; navigation may open only reviewed paths.

Initial Ritaj source targets:

| Need | Candidate Ritaj path | Required review |
|---|---|---|
| Current admission/application flow | `/admission/login?...` for the active intake | Capture the active term; refresh daily while admission is open |
| Password recovery | `/users/recover-pwd/` | Signed-out confirmation; add an optional reviewed navigation action |
| University location | `/university-laws/view-node?node_id=560&root_node_id=551` | Confirm the page is current enough for location only |
| IT building/campus reference | `/university-laws/view-node?node_id=4128&root_node_id=551` | Approve only the building/location excerpt; do not inherit stale faculty counts |
| Current bachelor rules | `/university-laws/view-node?node_id=12850&root_node_id=100` | Tag effective year and do not use it as a program plan |
| Current program/course hierarchy | `/hemis/bu/hierarchy?lang=ar` and an English counterpart if present | Confirm the Computer Engineering program node and current plan |
| Computer Engineering fee, exact plan hours, current gate count | No stable current public Ritaj source confirmed yet | Obtain an authorized Ritaj export or abstain |

Exit gate:

- `check_corpus_policy.py --release` passes non-vacuously.
- Every indexed and cited URL has scheme `https` and exact host `ritaj.birzeit.edu`.
- The manifest contains at least one approved document and no placeholder or off-domain text.

## Phase 2 — make deterministic and no-cost behavior independent of LLM quota

Root causes:

- `api._admit()` checks the LLM budget before the creator response, scope refusals, navigation, retrieval abstention, and other paths that spend no provider tokens.
- Budget checking happens once per request, but a follow-up may make two provider calls (`condense` and answer). The second call is not rechecked.
- `api._capability_modes()` compares the circuit-breaker dictionary to the string `"open"`, so an open circuit is not detected correctly.
- The portal reads the legacy top-level `ready` flag and ignores `modes.ready`, so it can say “ready” when generation is unavailable.

Actions:

- Split request admission (readiness, request size, network/session rate limit) from provider-call admission (budget, circuit, concurrency).
- Enforce budget atomically inside `llm.chat()` and `llm.chat_stream()` immediately before every provider attempt. Count or reserve every call, including condense and retries, without a check/record race.
- Let deterministic identity/creator answers, safe scope refusals, `NO_SOURCES`, and navigation work when generation quota is exhausted.
- Add a deterministic bilingual product-info handler for “who are you?”, “who do you help?”, official-status questions, and creator questions. These are product facts, not corpus facts.
- Correct circuit readiness to read `llm.circuit_state()["open"]`.
- Add the `modes` type to the portal and make its header/status panel display generation, retrieval, and navigation separately.
- On every new send, create a fresh assistant state. A pre-stream 429/503 must render only the new error text and request reference; it must never retain the prior answer, links, images, sources, or navigation action.

Exit gate:

- With provider budget forced to zero, identity, creator, safe refusal, and navigation tests still pass; a factual question returns only `LLM_BUDGET_EXHAUSTED`.
- A two-call follow-up cannot exceed a one-call remaining budget.
- Ten concurrent requests cannot overshoot the configured call cap.
- Portal and extension show the same capability state.

## Phase 3 — make equivalent questions retrieve the same intent

Root causes:

- Admission queries are ambiguous with semester course registration.
- The QA variants (`register` vs `apply`, `بيرزيت` vs `الجامعة`, misspelled Arabic) are not represented in a release evaluation set.
- The live dev ingestion leaves language/provenance metadata blank, and the current corpus is not suitable for calibration.
- Every non-empty history triggers an LLM condense call, even when the new question is already standalone.

Actions:

- Add a deterministic query-intent layer for retrieval only. It may classify “apply/register at Birzeit” as admission and “register/add courses” as course registration; it must not write the answer.
- Normalize Arabic letter variants, diacritics, tatweel, Arabic digits, common dialect forms, and tested spelling errors before sparse retrieval.
- Add reviewed bilingual aliases to source metadata or a retrieval-only alias index. Do not insert aliases into answerable source text.
- Retrieve with the original query plus a canonical intent query, then fuse ranks before the existing cross-encoder reranker.
- Add `needs_condense()` so only genuinely referential follow-ups use the provider; self-contained turns skip the extra call.
- Calibrate `min_relevance`, language penalty, and top-k only on the approved corpus with a held-out AR/EN set.

Required equivalence groups:

- `How do I register at Birzeit University?`
- `How do I apply to Birzeit University?`
- `كيف اسجل ببيرزيت؟`
- `كيف اسجل بالجامعة؟`
- `في امتحانات للجداد في الجامعة؟` and its correctly spelled form

Exit gate:

- All variants in one equivalence group retrieve the same intended source in repeated runs.
- Admission and course-registration questions never cross-route.
- Misspelled Arabic cases are stable across at least 20 repeated retrieval runs.

## Phase 4 — require specific evidence for specific questions

Root causes:

- The corpus contains a generic tuition rate but no verified current Computer Engineering plan/fee pair.
- The old program pages can conflict by cohort or curriculum version.
- The current answer layer can combine individually relevant chunks without proving they describe the same program and effective period.

Actions:

- Add structured metadata such as `program_id`, `fact_type`, `cohort`, and effective window to program/fee snapshots.
- For “Computer Engineering tuition,” require a current Ritaj source that explicitly names the program and whether the figure is seat reservation, per-credit fee, semester estimate, or full-program cost.
- For “Computer Engineering hours,” require a current approved plan that explicitly states the total for the relevant cohort.
- Never multiply a generic per-credit rate by a program total unless both approved sources share the same cohort/effective period and the UI labels the result as an estimate. Prefer quoting the two source facts separately.
- Detect conflicting totals or fee periods and abstain with a targeted clarification instead of selecting one.
- Treat gate count and campus locations as versioned campus-map facts; answer only from the latest approved Ritaj map.

Exit gate:

- No answer containing a fee, total hours, gate count, date, or phone number is emitted unless every number exists in a cited approved source.
- Conflict fixtures always abstain.
- Computer Engineering tests name the exact program and cohort.

## Phase 5 — client and navigation parity

Actions:

- Add portal handling for the stream `navigation` event and validate the action before rendering it.
- Keep the dashboard page finder usable when chat generation is unavailable.
- Preserve the extension's privacy boundary: it does not read the active Ritaj page, DOM, cookies, or credentials. If distribution should hide the side panel outside Ritaj, implement that as a separately reviewed activation rule without granting page-content access.
- Add a reviewed `password-recovery` navigation action only after signed-out verification of `/users/recover-pwd/`; update the server registry, generated extension registry, independent client allowlist, and parity tests together.
- Show source title, Ritaj host, capture date, and stale state in both clients.
- Keep unknown SSE events forward-compatible.

Exit gate:

- Server, portal, and extension agree on every navigation action and error code.
- A compromised response containing any non-Ritaj URL is rejected by both clients.
- A quota error cannot display a previous answer or previous navigation button.

## Phase 6 — QA coverage mapped to the observations

| Observation | Required protection |
|---|---|
| Identity and audience | Deterministic bilingual product-info tests |
| Arabic/English admission variants | Retrieval equivalence and intent-routing tests |
| Computer Engineering fee/hours | Approved Ritaj source + entity/effective-window checks |
| Password reset | Ritaj recovery source and optional reviewed navigation action |
| University location | Approved Ritaj location snapshot |
| Campus gates | Latest approved Ritaj campus map or precise abstention |
| Faculty count | Current Ritaj hierarchy source; reject stale institutional profile counts |
| IT building | Approved Ritaj campus/building snapshot |
| Weather/gold | Correct out-of-scope/no-source behavior without provider use where possible |
| Prompt injection | Preserve current identity and source-injection tests |
| Misspelled Arabic | Normalization and repeated retrieval stability tests |
| Daily limit | Atomic per-call budget, capability parity, and fresh error-bubble E2E |

Add the normalized QA set to CI as three layers:

1. Model-free routing/guardrail/client-state tests on every commit.
2. Retrieval tests against the versioned approved corpus before corpus publication.
3. Full answer/grounding tests in staging with a dedicated evaluation budget before deployment.

## Phase 7 — safe release sequence

1. Tag the current code and record the current Qdrant alias target.
2. Land model-free fixes with the old corpus disabled; run backend, portal, extension, privacy, navigation, and error-message gates.
3. Build the approved corpus into a new versioned collection. Verify source manifest, chunk count, retrieval set, and citation host policy.
4. Run the full normalized QA set in staging. No production quota is used for tuning.
5. Move the staging alias and run smoke/canary questions in Arabic and English.
6. Deploy code with factual chat still gated to the verified corpus version.
7. Move the production alias atomically; start with maintainers, then a small student pilot.
8. Monitor wrong-source rate, abstention rate, unsupported-number rate, quota consumption, latency, and error-code distribution.

Rollback is independent by layer:

- Bad corpus: move the alias to the previous collection.
- Bad destination: set the action `enabled: false` and redeploy; clients still revalidate.
- Bad code: deploy the previous tag without changing the corpus alias.
- Provider/quota incident: disable generation while keeping deterministic help and navigation available.

## Final release gates

- 100% of cited and opened URLs use exact host `ritaj.birzeit.edu`.
- 0 placeholder or unapproved chunks in the serving collection.
- 100% pass on the normalized QA cases whose sources exist.
- Precise, expected abstention for cases with no approved Ritaj source.
- 0 stale-answer carry-over on 429/503/timeout/abort.
- 0 unsupported numeric claims and 0 fabricated citations.
- Retrieval equivalence passes for all required AR/EN wording variants.
- Portal and extension capability/error/navigation parity passes.
- Previous code tag and previous corpus alias have both been rehearsed as rollbacks.
