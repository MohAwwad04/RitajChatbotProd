# Ritaj RAG system review

Review date: 20 September 2026
Reviewed branch baseline: `roadmap/2026-release` at `1679026` (extension v1.3.1)

## Executive assessment

The software architecture is substantially stronger than the current answer
quality. The repository has a real hybrid RAG pipeline, explicit provenance
policy, multilingual retrieval, deterministic navigation, abstention,
post-generation grounding, prompt-injection sanitization, good client boundary
checks and broad model-free tests. The v1.3.1 unpacked extension supplied for
this review is byte-identical to the release source for every runtime file.

The system is not release-ready as a factual university assistant. The blocker
is the knowledge base, not a missing RAG component: there are zero approved
Ritaj sources and no published verified corpus. Production therefore correctly
returns `NO_CORPUS`. The old local Qdrant directory holds 88 July-era points
from the former `data/raw` corpus, while the newer quarantined corpus and prior
live notes describe 92 chunks. That database is stale, unversioned relative to
the current source tree, and contains unapproved material. Sharing it as though
it were the current trusted database would preserve the answer-quality problem.

The collaborator workflow added with this review instead builds a clearly
labelled local database from the editable quarantine documents, packages it
without secrets, and keeps the production provenance gate intact.

## System map

| Stage | Implementation | Assessment |
|---|---|---|
| Source intake | `data/sources.yaml`, `source_policy.py` | Strong fail-closed provenance design; currently 0/13 approved |
| Parsing/chunking | `ingest.py` | Markdown-aware, preserves tables/lists, tunable 120-word target; PDFs are plain text extraction only |
| Dense retrieval | multilingual E5, normalized vectors, Qdrant cosine | Appropriate for Arabic/English; model revision pinned |
| Sparse retrieval | in-process BM25 over the Qdrant corpus | Useful for course codes/numbers; whole corpus is loaded into process memory |
| Query expansion | reviewed intent patterns/canonical queries | Safer and more reproducible than LLM rewriting for known intents |
| Fusion | reciprocal-rank fusion | Sound because dense and BM25 raw scores are not directly comparable |
| Precision | BGE multilingual cross-encoder | Strong second stage; expensive on CPU and a major latency contributor |
| Freshness/language | metadata penalties after reranking | Sensible soft preferences; effectiveness depends on complete metadata |
| Abstention | reranker floor before generation | Correct design; threshold needs approved-corpus calibration |
| Generation | OpenAI-compatible Gemma endpoint | Prompt is source-only, bilingual and citation-aware |
| Source defense | instruction sanitization plus fenced untrusted context | Good layered defense; redaction patterns still require adversarial expansion |
| Verification | sentence grounding, citation checks, repair/fallback | Better than prompt-only grounding; embedding similarity is not factual entailment |
| Navigation | reviewed registry, server and client validation | Strong separation from generative URLs; 100% precision on the current 22-case set |
| Clients | React portal and MV3 side panel | Mature degradation/error handling; release extension was hard-wired to hosted API |
| Operations | readiness, rate limits, quota, logs, admin auth | Strong controls; ownership and rollback rehearsals remain incomplete |

## Findings by priority

### Critical: no approved factual corpus

- `data/sources.yaml` contains 13 candidate records and zero approved records.
- `data/corpus/CURRENT` is deliberately withdrawn.
- `python scripts/check_corpus_policy.py --release` fails because it validates
  zero approved records and zero published chunks.
- The development corpus includes off-domain compilations and explicit `SAMPLE`
  placeholders. It is useful for exercising the pipeline, not for supporting
  student decisions about fees, dates, rules or programs.

Required action: acquire authorized signed-out saves or owner exports, store
immutable snapshots, fill provenance/effective dates, obtain named approval,
and publish a verified versioned artifact. Improving retrieval against the
quarantine corpus cannot satisfy this requirement.

### Critical: answer-quality release evidence is absent

The release evaluation has 0/100 answerable cases and 0/25 calendar cases.
Navigation (22), personal-data (12), unanswerable (15) and adversarial sets are
present. `python scripts/eval_release.py --gate` therefore fails two required
categories. The older development golden set has useful cases, but it is tied
to unapproved facts and cannot be used as release evidence.

Required action: construct bilingual question/source/expected-answer cases only
after approved content exists. Keep train/tune/test splits by intent and source
version so calibration is not fitted to the same questions used for release.

### High: the local database was not reproducible from a clone

Before this review, `qdrant_storage/` was ignored, `.env.example` selected a
separate Qdrant server, the extension always called the hosted service, and the
tracked corpus pointer refused unverified content. A friend could clone the
repository but could not reproduce the database-backed local behavior.

Resolved for development by:

- `.env.collaborator.example`;
- `scripts/local_db.py` for setup/rebuild/status/export/import/serve;
- configurable `CORPUS_ROOT`, keeping the tracked withdrawal pointer untouched;
- an embedded `.local/qdrant` store with no cloud credentials or Docker;
- a generated `.local/chrome-extension` that targets localhost;
- a recoverable database import and a secret-safe full-project packager.

### High: dashboard retraining was misleading in remote alias mode

`/admin/train` rebuilt the plain `COLLECTION`, while production reads through
`QDRANT_COLLECTION_ALIAS`. It could report success without changing the corpus
students read, and it bypassed the versioned validate-then-swap publication
workflow. The endpoint is now local-embedded-only and returns HTTP 409 for
remote/alias configurations. Remote corpus changes must use the offline publish
workflow.

### High: latency remains outside the stated target

The last recorded live measurements in `STATUS.md` were roughly 20–30 seconds
warm against a 12-second target. The code has since removed duplicate embedding,
reranking, vector-store and connection work. A local end-to-end smoke answer in
this review took 42.4 seconds: 0.85 s recall, 3.86 s reranking, 28.63 s local
Gemma generation and 9.06 s final grounding. That is one cold-ish local sample,
not a p50/p95 and not a substitute for hosted measurement, but it confirms that
both generation and post-generation verification materially affect latency.

Required action: measure stage p50/p95 on the actual host and approved corpus.
Consider a smaller measured reranker/embedder, fewer candidates, ONNX/quantized
inference or a host with suitable acceleration only when the release recall and
grounding gates prove quality is retained.

### Medium: BM25 duplicates the corpus in application memory

The sparse index scrolls every document and vector out of Qdrant. Vectors are
cached only below 20,000 chunks, but document text and the BM25 structure still
live in process memory. This is acceptable for ~100 chunks and becomes an
operational risk as the corpus grows.

Required action: set an explicit supported corpus-size/memory budget and load
test it. At larger scale, evaluate Qdrant-native sparse vectors or a persisted
sparse index rather than an unbounded in-process duplicate.

### Medium: grounding similarity is not entailment

The post-generation guard compares sentence and passage embeddings. This is
useful for detecting unrelated claims, but a semantically similar passage can
contradict a number, date, program or cohort. The answer-level number guard is a
good additional layer, not a complete contradiction detector.

Required action: expand deterministic checks for dates, money, credit hours,
course codes and scoped program/cohort claims. Include adversarial near-match
cases where only one digit or negation differs.

### Medium: rebuilds are full and offline

Any source edit re-embeds the complete local corpus. That is simple and safe at
the present size, but there is no content-hash incremental update or deletion
ledger for larger corpora.

Required action: keep the full rebuild while the corpus is small. Add
content-addressed incremental ingestion only after measurements show a need;
retain immutable artifact manifests and full rebuild equivalence tests.

### Operational: release ownership is incomplete

`scripts/check_operations.py` reports nine unassigned primary/backup duties and
four unrehearsed recovery drills. Code cannot resolve this.

Required action: name owners/backups and rehearse corpus rollback, backend
rollback, navigation kill switch and secret rotation before a public pilot.

## Verification performed

- Backend: 602 tests passed before changes.
- Policy: navigation, client parity, extension, privacy, error-message, QA-case,
  query-intent and model-free release checks passed.
- Extension: 37 Node tests passed.
- Portal: ESLint and production Vite build passed.
- Portable local path: 92-point database built, exported, checksum-verified,
  imported into a clean temporary directory and opened successfully. Local
  readiness completed in 16.2 seconds; a full WF transcript question returned
  HTTP 200 with the correct answer, one valid citation and a grounded verdict.
- Expected blocking checks: corpus release gate failed for 0 approved chunks;
  release-set completeness failed for missing answerable/calendar cases;
  operations check failed for the unassigned/rehearsal items above.
- Extension parity: all eleven supplied v1.3.1 runtime text files matched the
  repository copy byte-for-byte; the icon assets are present in both trees.

Run the full verification again after every corpus/retrieval change. A better
single response is not evidence of a better RAG system; the before/after
evaluation set is.
