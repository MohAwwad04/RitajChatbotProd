# Ritaj Assistant

A bilingual (Arabic / English) assistant that helps Birzeit University students
find the right page in **Ritaj**, the university's student portal. A student
types a question in their own words ("where are my grades?", «وين جدول
امتحاناتي؟») and gets the exact click path plus a button that opens the correct
Ritaj page.

It is built as a **retrieval-augmented (RAG) system**: answers come from a small,
human-reviewed knowledge base. Language-model text is never the source of a link.

> An independent student project. Not an official Birzeit University service
> and not endorsed by the university. It never logs in, never reads a student's
> account, and never submits anything.

---

## How it works

```mermaid
flowchart TB
    S([Student]) --> E["Chrome extension<br/>(popup)"]
    S --> W["Web portal<br/>ritaj.awwad.si"]
    W -->|HTTPS| N["nginx reverse proxy<br/>(OVH VPS)"]
    E -->|HTTPS, direct| A["FastAPI backend<br/>(Docker on Hugging Face Spaces)"]
    N --> A

    subgraph A1 [Answer pipeline inside the backend]
        G[Scope guard] --> R1{Known calendar<br/>question or<br/>exact alias?}
        R1 -- yes --> OUT
        R1 -- no --> RET["Hybrid retrieval<br/>e5-large dense + BM25<br/>fused with RRF"]
        RET --> RR["Cross-encoder rerank<br/>bge-reranker-v2-m3"]
        RR --> F{Score above<br/>relevance floor?}
        F -- yes --> OUT["Reviewed route:<br/>click path + button"]
        F -- no --> SM["Fallback:<br/>Site Map button"]
    end

    A --> G
    RET <--> Q[("Qdrant vector DB<br/>(embedded in the container)")]
    OUT --> S
    SM --> S
```

**One request, step by step**

1. **Client.** The student asks from the Chrome extension (popup) or the React
   web portal. The client sends the message and the recent turns.
2. **Edge.** The extension calls the backend directly. The web portal at
   `ritaj.awwad.si` goes through nginx, which terminates TLS, rate-limits chat
   per visitor and proxies to the backend.
3. **Scope guard.** Requests to act on an account, to see someone else's data,
   or anything harmful or off-topic are declined. If a relevant page exists,
   the reply still points to it so the student can do it themselves.
4. **Fast paths.** Academic-calendar questions and exact reviewed phrasings
   ("open my schedule", «افتحها») are answered at once, with no model call.
5. **Retrieval.** The question is normalised (Arabic letter variants, diacritics),
   expanded with a reviewed canonical phrasing when an intent matches, then
   searched two ways: dense vectors (**multilingual-e5-large** in **Qdrant**)
   and keywords (**BM25**). The two rankings are merged with **Reciprocal Rank
   Fusion**.
6. **Rerank.** A cross-encoder (**bge-reranker-v2-m3**) scores the top
   candidates against the question.
7. **Decision.** If the best route clears the relevance floor and agrees with
   the detected intent, the student gets that page's reviewed click path and an
   "Open" button. Otherwise they get the Site Map, never a guess.

**Safety rules built into the code (each has a test)**

- **No model ever produces a URL.** Answers carry a route *id* from
  `data/navigation.yaml`. The server maps it to a reviewed address and the
  extension checks it again before opening a tab.
- **Navigation does not depend on the model or the database.** If retrieval
  fails, the student still gets the Site Map route.
- **Only approved sources are indexed.** Approval means a named reviewer, a
  checksum and a date.
- **Logs are aggregate by default.** Student IDs and emails are redacted.

---

## Data flow: from a Ritaj page to an answer

```mermaid
flowchart LR
    P["Ritaj menu page<br/>(observed by a reviewer)"] --> SN["Snapshot<br/>data/snapshots/"]
    SN --> SY["Review queue<br/>data/sources.yaml<br/>approved + checksum"]
    SY --> IN["Ingest + chunk<br/>scripts/build_index.py"]
    IN --> EM["Embed<br/>e5-large, 1024-dim"]
    EM --> AR["Versioned corpus artifact<br/>data/corpus/VERSION/"]
    AR --> QD[("Qdrant")]
    AR --> BM["BM25 index<br/>(in memory)"]
    NV["Route registry<br/>data/navigation.yaml"] --> API["Backend"]
    QI["Intent phrasings<br/>data/query_intents.yaml"] --> API
    QD --> API
    BM --> API
```

The current corpus (`20261009-2f25d5a664`) holds 27 reviewed route notes; the
registry holds 33 reviewed destinations. A corpus build is immutable and
versioned, so a bad release rolls back by switching `data/corpus/CURRENT`.

---

## Models

| Role | Model | Size | Used on every question? |
|---|---|---|---|
| Embedder | [`intfloat/multilingual-e5-large`](https://huggingface.co/intfloat/multilingual-e5-large) | 560 M params, ~2.2 GB (fp32) | Yes |
| Reranker | [`BAAI/bge-reranker-v2-m3`](https://huggingface.co/BAAI/bge-reranker-v2-m3) | 568 M params, ~2.3 GB (fp32) | Yes |
| Generator | [`qwen3:0.6b`](https://ollama.com/library/qwen3) via Ollama | 0.75 B params, Q4_K_M, 522 MB | **No.** Production runs `NAVIGATION_ONLY=1`, which answers with reviewed routes. The model is only called in full-RAG mode and by the admin evaluation tools. |

All weights are pinned to exact revisions and baked into the Docker image, so
the container never downloads a model at runtime.

---

## Tech stack

| Layer | Technology |
|---|---|
| Backend | Python 3.11, FastAPI, Uvicorn, Pydantic |
| Retrieval | sentence-transformers, PyTorch (CPU), Qdrant, rank-bm25, Reciprocal Rank Fusion |
| Language | Custom Arabic normalisation, bilingual answers, RTL support |
| LLM runtime | Ollama, OpenAI-compatible client (any compatible endpoint works) |
| Web portal | React 18, TypeScript, Vite |
| Browser client | Chrome extension, Manifest V3, `storage` permission only |
| Admin console | Login-gated (bcrypt), usage stats, retrieval trace, live tuning |
| Hosting | Docker on Hugging Face Spaces (Qdrant embedded in the container), nginx + Let's Encrypt on an OVH VPS |
| Quality | pytest, Node test runner, Playwright end-to-end tests, GitHub Actions with policy, privacy, SBOM and secret-scan gates |

---

## Run it locally

```bash
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
cp .env.collaborator.example .env
ollama pull qwen3:0.6b          # only needed for full-RAG mode
python scripts/local_db.py setup

pytest -q                       # model-free test suite
python scripts/local_db.py serve
```

Open http://127.0.0.1:8000 for the portal. To use the extension against your
local backend, load `.local/chrome-extension/` unpacked at
`chrome://extensions`. Full collaborator setup: [`COLLABORATOR_SETUP.md`](COLLABORATOR_SETUP.md).

Hardware: the embedder and reranker need about **3–3.5 GB of RAM** once warm.
Plan for a machine with at least 4 GB free.

---

## Repository layout

```
src/ritaj/              FastAPI backend: retrieval, guardrails, navigation, admin
ritaj-student-portal/   React web portal, served by FastAPI at /
chrome-extension/       Manifest V3 extension (popup)
data/navigation.yaml    every destination the product is allowed to open
data/query_intents.yaml reviewed phrasings that map wording to intent
data/sources.yaml       corpus review queue; nothing is indexed until approved
data/corpus/            versioned, prebuilt corpus artifacts
data/eval/              routing evaluation sets (dev and held-out)
deploy/vps/             nginx config for the ritaj.awwad.si front door
scripts/                build, deploy, evaluation and policy gates
tests/                  backend tests
```

---

## Evaluation

Routing settings were chosen on a development set only, then scored once on a
held-out set frozen before the code change
([`docs/ROUTING_CALIBRATION.md`](docs/ROUTING_CALIBRATION.md)):

| Held-out set (44 questions) | Result |
|---|---|
| Questions that should open a page | 23 / 34 correct |
| Questions that should be declined | 10 / 10 declined |
| Wrong page opened | 0 |
| Overall, selected settings | 33 / 44 |
| Best possible setting on held-out (oracle) | 34 / 44 |
| Baseline: always answer "Site Map" | 10 / 44 |

Test suite on the latest commit: **680 passed, 3 skipped, 2 expected failures**.

---

## More documentation

- [`HANDBOOK.md`](HANDBOOK.md): architecture, deployment, corpus process, operations, security
- [`deploy/vps/README.md`](deploy/vps/README.md): the nginx front door on the VPS
- [`docs/OPERATIONS.md`](docs/OPERATIONS.md): ownership and drills
- [`STATUS.md`](STATUS.md): historical status log (August 2026)

---

## Status and licence

A student project on free and low-cost hosting, with no availability guarantee.
