# Where this project stands — 25 August 2026

A living status document. [`README.md`](README.md) says what this is;
[`HANDBOOK.md`](HANDBOOK.md) says how it works. **This file says what is broken
right now, what was ruled out, and which decision is waiting.**

Every claim carries the command or log line it came from.

---

## The one-paragraph version

**The assistant answers.** The model blocker is fixed: Cloudflare's edge was
unreachable from Hugging Face Spaces, so the provider moved to Hugging Face
Inference Providers — a configuration change, no code. Live chat returns
grounded answers in Arabic and English. What remains is not infrastructure:
**the corpus is unverified and roughly a third of it is placeholder text**, the
citation link map is joined on a key that no ingest path produces, and answers
take 20–30 s against a 12 s target. It is testable end to end today; it is not
ready to put in front of students.

**Update, 25 August.** Two rounds of manual QA were run against the live
deployment and their 22 observations are now a checkable fixture
(`data/qa/observations.yaml`). Acting on them: the unverified corpus is
withdrawn and cannot be re-served by accident, the broken citation join is gone,
identity and quota behaviour no longer depend on the provider, equivalent
phrasings retrieve the same intent, and a number that appears in no cited source
can no longer be emitted. What has NOT changed is the blocker — no Ritaj source
is approved, so factual chat abstains with `NO_CORPUS`. See
[`docs/QA_REMEDIATION_RELEASE.md`](docs/QA_REMEDIATION_RELEASE.md).

**Update, 6 September.** Two things that were invisible are now measured. The
Chrome extension's release trail is reconstructed and recorded
(`release/extension-releases.json`, `chrome-extension/CHANGELOG.md`): the last
archive built was **v1.2.0 from `a345d68` on 20 Aug**, it was **missing four ES
modules the side panel imports**, and it fails 11 of 26 checks in real Chromium.
v1.3.0 has never been packaged or submitted. And the answer pipeline now reports
where its seconds go, with four per-answer duplications removed. See §3.3 and
§3.4.

---

## 1. What is live and working

```
https://mohawwad04-ritaj-rag.hf.space
```

| Surface | State | Evidence |
|---|---|---|
| `/live` | `{"status":"live","state":"ready"}` | HTTP 200 in 0.78 s |
| `/capabilities` `modes` | all five true | live probe |
| Vector database | Qdrant Cloud, AWS `us-east-1`, 92 chunks readable | `retrieval_ready: true` |
| **Chat** | **HTTP 200, grounded, AR + EN** | 4 live calls, 22 Aug |
| Navigation | 4 reviewed destinations, AR + EN | `/v2/navigation/resolve` |
| Admin console | login works as `ritaj-admin` | session token issued |
| Extension → live backend | **6/6 checks**, chat `HTTP 200 (streamed)` | `node scripts/e2e_live.mjs` |

Test suite: **415 backend**, **29 extension**, **20/20** Chromium E2E, **13/13**
against the real Qdrant cluster.

**Policy gates: 4 of 5 green.** `check_corpus_policy.py --release` **exits 1
with 276 findings** — every published chunk has no source URL, is not marked
approved, and is absent from the artifact manifest. That is the gate working:
the live corpus is exactly the material it exists to reject, published by
explicit decision (§6). `check_operations.py` also exits 1 (13 unassigned
duties). Calling these green would be the single most misleading line in this
document.

---

## 2. The model blocker — resolved 22 August

### What it was

Every chat call died with `ConnectTimeout('_ssl.c:999: The handshake operation
timed out')` after ~50 s, while retrieval against Qdrant Cloud worked from the
same container.

### The measurement that settled it

`GET /admin/egress` (`src/ritaj/egress.py`) probes DNS, TCP and TLS as separate
phases from inside the container, against a fixed target set. Run 22 Aug:

| Target | Port | DNS | TCP | TLS |
|---|---|---|---|---|
| `api.cloudflare.com` | 443 | 4.2 ms | **2.3 ms OK** | **TIMEOUT at 10 s** |
| `cloudflare.com` | 443 | 5.5 ms | **3.5 ms OK** | **TIMEOUT at 10 s** |
| `pypi.org` | 443 | 3.6 ms | 2.2 ms OK | **28.4 ms OK** |
| `router.huggingface.co` | 443 | 8.1 ms | 3.1 ms OK | **27.2 ms OK** |
| Qdrant cluster (control) | 6333 | 3.9 ms | 3.3 ms OK | 36.5 ms OK |

Three things follow, and two of them correct what this file said on 21 Aug:

1. **Port 443 is not blocked.** Two unrelated hosts complete a handshake in
   under 30 ms. The open question in the old §7 is answered.
2. **It is not `api.cloudflare.com` specifically — it is Cloudflare's edge.**
   `cloudflare.com` is a different host on different addresses (104.16.x vs
   104.19.x) and fails identically.
3. **TCP connects, then TLS hangs.** A firewall dropping packets would fail at
   connect. Something accepts the connection in 2 ms and never completes the
   handshake, which is why `httpx` reported it as a *connect* timeout and why
   the TCP and TLS layers had never been told apart.

**Disproved along the way:** `llm.py` calls `httpx.post()` at module level, so
`trust_env` defaults to `True` and an injected `HTTPS_PROXY` would have rerouted
the production path. No proxy variables are set, and the probes behave
identically with `trust_env` on and off. The client was never the cause.

### The fix

Provider moved to Hugging Face Inference Providers. OpenAI-compatible, so it is
three configuration values and **no code change**:

```
LLM_BASE_URL   https://router.huggingface.co/v1     (Space secret)
LLM_MODEL      google/gemma-4-26B-A4B-it            (same model Cloudflare served)
LLM_API_KEY    = HF_TOKEN
```

Verified live afterwards: 4 calls, all HTTP 200, all `grounding: grounded`,
Arabic and English, `circuit: {open: false, consecutive_failures: 0}`.

### Spend guard, rebuilt for the new provider

Neurons are a Cloudflare unit; on this router they measure nothing, so
`LLM_DAILY_NEURON_BUDGET=0` and `LLM_DAILY_CALL_CAP=20` replaces it.
`LLM_DAILY_CALL_CAP` existed in `config.py` but was missing from
`deploy_space.py`'s `SPACE_VARIABLES`, so it had never been deployable; added.

Rates measured directly from the router's own `estimated_cost` field, solved
from two calls of different shapes:

```
$0.070 / M input tokens      $0.340 / M output tokens
-> $0.000382 per 4000-in / 300-out RAG answer
```

| | Capacity at that rate |
|---|---|
| HF free (~$0.10/mo credit, **figure not independently verified**) | ~262 answers/month, ~8/day |
| HF PRO, $9/mo (~$2.00 credit) | ~5,200 answers/month, ~175/day |

The account is confirmed free (`whoami-v2`: `isPro: false`). Eight answers a day
is a test budget, not a pilot budget. One answer can cost **two** provider calls
— `generate.condense` runs on follow-ups.

---

## 3. What is now the critical path

### 3.1 The corpus is unverified, and a third of it is placeholder

`data/corpus/unverified-2026-08-20/`, currently serving:

- **31 of 92 chunks (34%) carry explicit `(SAMPLE — verify …)` markers.**
  "Unverified" reads as *not yet checked*; this is *placeholder by
  construction*.
- The manifest records **no provenance at all**: `"documents": 0`,
  `"sources": []`, and `sources_sha256` is
  `e3b0c44298fc…b855` — the SHA-256 of the empty string. `publish()` derives
  that hash from `sources`, which the `--dev` path passes empty. The one durable
  record of what went in records nothing, and `/capabilities` serves that empty
  hash to every client as if it were a checksum.
- Both clients show a permanent banner, in Arabic and English. That is the only
  thing making this honest.

One real Ritaj page removes the banner — `https://ritaj.birzeit.edu/academic-calendar`
through HANDBOOK §5.

### 3.2 Citation links are joined on a key nothing produces — RESOLVED 25 August

> **Resolved.** The second map is gone rather than repaired. `links.py` now
> builds the link from the cited chunk's own stored `canonical_url` and
> re-validates it against the source policy, so the citation, the model's source
> header, the sources panel and the clickable link are the same string by
> construction. `data/links.yaml` is archived at
> `data/archive/links.yaml.withdrawn` with the reasoning; the extension's
> citation host set was narrowed from four hosts to the one the corpus policy
> admits, and `scripts/check_client_parity.py` now fails if server, extension
> and portal drift apart. The concern below — that fixing the join would
> decorate SAMPLE text with an official-looking URL — is closed from the other
> end too: the unverified corpus is withdrawn and `REQUIRE_VERIFIED_CORPUS`
> refuses to serve one.
>
> The original finding is kept below because it is the reason the design
> changed.

`data/links.yaml` is keyed by filename-with-extension (`tuition_and_fees.md`).
Neither ingest path ever writes that:

- `ingest.py:187` (production) — `"source": source.id` → `academic-calendar-en`
- `ingest.py:286` (dev/directory) — `"source": path.stem` → `tuition_and_fees`

Measured with `links.links_for()`:

```
live dev-corpus metadata  -> []
a future approved corpus  -> []
test-style ".md" key      -> the link
```

Live answers confirm it: `sources: 6, links: 0` on every call. `tests/test_links.py`
passes because it builds its own map with `.md` keys, so it tests the selection
algorithm and never the join. `links.yaml`'s own header states the contract that
broke — *"ingest.build_index, which sets meta["source"] = path.name"* — and the
code says `path.stem`.

**Approving a real source will not fix this**: `sources.yaml` ids
(`academic-calendar-en`) share no namespace with the link map
(`academic_calendar_fall_2025_2026.md`). Fix it *before* the first approval, and
gate link attachment on `manifest.verified` in the same change — otherwise the
first thing the fix does is decorate SAMPLE text with an official-looking
`birzeit.edu` URL. Right now the dead join is the only thing preventing that.

### 3.3 Latency is 2–3× the target — measured, and the CPU half fixed (6 Sep)

Four live calls, 22 Aug: **42.6 s** (cold), **19.7 s**, **29.9 s**, **23.4 s**.
The target is p95 ≤ 12 s. Hugging Face's proxy returns 502 at ~53 s, so the cold
call has roughly ten seconds of headroom. n=4 **cannot establish a p95** — this
is a signal that the target is missed, not a measurement of by how much. The
router itself answered a bare completion in 1.3 s from a laptop, so the time is
being spent inside the container (embed + rerank on `cpu-basic`), not at the
provider.

**Nothing could say which stage, and that was the first thing to fix.** `/chat`
started its stopwatch *after* `condense` and `retrieve` had already run, so
embedding, search and rerank were outside `latency_ms` entirely. `/chat/stream`
— the route the extension uses — recorded no latency at all. Of 888 rows in
`chat_log.jsonl`, **7 carry a timing**. There is now a `Profile` per request
(`src/ritaj/timing.py`): stage milliseconds land in the chat log next to the
verdict, `first_token` is marked separately from the total because it is what a
student actually waits through, and `/admin/usage` reports a p50 and p95 per
stage, slowest first.

Then, four things the container was doing more than once per answer. All four
are call-count reductions, all four are proven to leave the numbers unchanged
(`tests/test_latency.py`), and none of them touches retrieval quality, the
abstention floor or the grounding threshold:

| | before | after |
|---|---|---|
| Cross-encoder `predict` calls | 2 (one per query) | **1** (same 40 pairs, one batch) |
| Embedder `encode` calls | 4 | **2** |
| Texts through the embedder | 16 | **4** |
| Vector-store requests | 2 | **1** |
| TLS handshakes to the provider | 1 per call | **0** after the first |

- **The reranker ran twice over the same candidates.** `retrieve._rerank_over`
  scores the pool against the student's words and against the reviewed canonical
  phrasing, keeping the higher — as two sequential passes of a 568M-parameter
  cross-encoder over the same twenty chunks, on two cores, with the student
  watching an empty panel. `rerank.best_scores` sends all forty pairs in one
  batch and takes the per-passage max. Identical scores, identical ordering.
- **The grounding guardrail re-derived vectors the index already held.**
  `grounding.check` embedded the answer's sentences *and* the retrieved chunks;
  the chunk vectors were computed at ingest, stored in Qdrant, and read back
  into this process at startup by `vectorstore.get_all(with_vectors=True)` —
  then thrown away. They are kept now (`bm25.document_vectors`) and looked up.
  A miss still embeds, so this can only be faster, never less accurate.
- **Two searches meant two of everything.** One `encode` per query and one
  Qdrant round trip per query, in series, in front of the first token. Both are
  batch APIs; both are now called once.
- **Every provider call paid a fresh TLS handshake.** `llm` used
  `httpx.post`/`httpx.stream`, the conveniences that build and discard a client
  per request. It keeps one pooled client now.

**And one call that could not succeed.** `generate.condense` rewrites a
referential follow-up into a standalone question, with `max_tokens=150`
hard-coded. The configured model emits `reasoning_content` before `content` and
that reasoning bills against the same cap — measured at ~70% of output, which is
exactly why `max_tokens` for answers is 2048 and not 1024. At 150 the budget is
spent thinking, the provider returns 200 OK with empty content,
`llm._require_answer` raises, and `condense` swallows it and retrieves on the
raw message. So every referential follow-up bought a full provider round trip,
in front of the first token, for a rewrite that could never arrive. It is now
`condense_max_tokens` (default 640) in the calibration tab, and **0 turns the
call off entirely** — that is the remaining latency lever on follow-ups, and it
is a product decision, not a default.

**What is NOT fixed: generation itself.** It is the dominant term and it is a
reasoning model spending ~70% of its output budget before it writes a word. The
documented attempts to switch that off (`reasoning_effort`, `reasoning.effort`,
`thinking.type=disabled`) were all silently ignored by the provider on 20 Aug.
Getting under 12 s p95 from here means changing the model, which changes answer
quality and is a decision for a human with the evaluation set in front of them —
not a tuning change. **Re-measure before deciding**: the stage breakdown now
exists, and the four fixes above landed after the 22 Aug numbers were taken.

### 3.4 The extension's release trail did not exist — reconstructed 6 September

**"Which build is in the Chrome Web Store?" had no answer.** The manifest said
`1.3.0`; the only archive on disk said `1.2.0`; **three different extension
trees had been committed under the string `1.2.0`**; there was no changelog, no
release ledger, no store item id, and nothing recording whether any build had
ever been uploaded.

What the evidence says, all of it checkable:

- The archive was built **2026-08-20 12:45 UTC from `a345d68`** — established by
  hashing its eleven members against every commit that touched
  `chrome-extension/`. `a345d68` and its parent `1853dcf` match byte for byte;
  every later commit differs.
- **That archive is incomplete.** `scripts/package_extension.py` carried a
  hand-written allowlist of seven files plus icons. Four modules were added to
  the extension afterwards — `actions.js`, `actions.generated.js`, `links.js`,
  `transport.js` — and `sidepanel.js` imports all four. The packager could not
  notice: an allowlist verifies that the files it names are present and has no
  way to know about a file it does not name. The archive was well-formed,
  reproducible and correctly checksummed the whole time.
- **Measured, not inferred**: rebuilt with the old seven-file list and loaded in
  real Chromium, the package fails **11 of 26** E2E checks — the language
  toggle, the page finder, the status pill, citation-link validation, clear
  history. Rebuilt with the derived list it passes **25 of 26** (the miss is a
  blocked network in the test container).
- `1.2.0` was set in `ea07e666` and never bumped, while `c8b1fa86`, `c82b6248`,
  `1853dcf5`, `a345d68f` and `89508b71` all changed packaged files afterwards.
  Anything installed as "1.2.0" is one of several builds and the version cannot
  say which.
- **v1.3.0 has never been packaged or submitted** — the tab-scoped side panel,
  the rewritten citation-link policy and the navigation hardening are all still
  uncommitted working-tree changes.

Fixed so it cannot recur:

- `scripts/extension_bundle.py` derives the package contents from the manifest's
  entry points by following every import; `package_extension.py` builds from
  that and refuses when it disagrees with the reviewed `DECLARED` list. Both
  directions fail — a module that would be dropped, and one that would ship
  unreviewed.
- `chrome-extension/CHANGELOG.md` — every manifest version must have a section
  or `check_extension.py` fails.
- `release/extension-releases.json` — the ledger of builds that left the repo,
  with a payload fingerprint independent of the zip. One version string may not
  cover two payloads; `scripts/record_extension_release.py` appends to it and
  records the store outcome.
- `tests/test_packaging.py` names the four missing modules explicitly.

**Still needs a human**: commit the 1.3.0 work, rebuild from the tag (the
current archive was built `--allow-dirty` and is flagged as such in the ledger),
submit, then record the item id and the approval date.

---

## 4. Everything else outstanding

- **Three credentials need rotating** — Cloudflare, Hugging Face and Qdrant, all
  pasted into a chat transcript. The Qdrant key decodes to `"access":"m"`, full
  manage rights. **Note the new coupling:** `LLM_API_KEY` is now `HF_TOKEN`, so
  rotating the HF token breaks deployment *and* inference together.
- **Store screenshots are dated 6 July** and predate the redesign entirely.
- **13 unassigned duties and undrilled rollbacks** — `check_operations.py` exits 1.
- **`release` branch is unprotected.**
- **No accuracy number exists** for this product: `answerable 0/100`,
  `calendar 0/25`. Now unblocked — the model answers, so the evaluation can run.
- **`Dockerfile:60` copies `src` before the model bake at line 69**, so any
  source edit re-downloads the embedder and reranker (~4 GB). Moving the bake
  above `COPY src` — it depends only on the lock layer — turns a source change
  from a long rebuild into a short one.

---

## 5. Not verified by anyone

- The **$0.10/month** free Inference credit. The per-token rates and the free
  account are measured; the credit figure is taken from Hugging Face's
  documentation and was not confirmed against this account's balance.
- **Latency as a distribution.** Four samples cannot establish a p95.
- Three consecutive cold starts.
- `scan_pii` against real Ritaj markup.
- Whether the Cloudflare edge block is permanent, region-specific or transient.
  It was measured once, from one container. Nothing here says it will still be
  true next week — only that it is not this project's to fix.
- Whether Oracle A1 capacity is available, and whether a re-locked ARM
  dependency set builds. **No longer on the critical path** — Option B was
  investigated on 21 Aug and is now unnecessary.

---

## 6. What changed on 20–22 August

- Deployed from scratch after the Space had been dead since 6 July.
- Connected Qdrant Cloud; verified publish/alias/rollback 13/13 against the real
  cluster.
- Approved four navigation destinations; `/hemis/courses` stays disabled.
- Published the unverified corpus with a banner, by explicit decision.
- Consolidated sixteen planning documents into `README.md` + `HANDBOOK.md`.
- **22 Aug:** added `GET /admin/egress`, measured the network path, moved the
  provider to Hugging Face, replaced the neuron budget with a call cap, and got
  the assistant answering live in both languages.
