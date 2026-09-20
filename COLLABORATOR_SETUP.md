# Local collaborator setup

This is the reproducible handoff for the Ritaj RAG backend, its editable
development knowledge base, and Chrome extension v1.3.1.

The important distinction is:

- `data/quarantine/*.md` is editable development content. It includes
  unapproved and placeholder material and is useful for improving retrieval,
  prompts and answer quality locally.
- `data/sources.yaml` plus `data/snapshots/` is the production intake path.
  A record must have approved provenance, an exact snapshot hash and an
  authorized acquisition method before production will index it.
- `.local/qdrant/` is generated data. Do not edit Qdrant files by hand; edit the
  source Markdown or approved snapshots and rebuild.

## 1. Get the project

The GitHub repository is private. The owner must invite the collaborator with
write access before the collaborator can clone or push. The current handoff
branch is `collaboration/local-rag-handoff`.

```bash
git clone --branch collaboration/local-rag-handoff https://github.com/MohAwwad04/NLP_Project.git
cd NLP_Project
```

If GitHub access is not available, use the generated
`ritaj-collaborator-bundle.zip`. It contains the same source tree plus
`database/ritaj-local-db.zip`; it deliberately contains no `.git` history,
secrets, chat logs, virtual environment, Node modules or production database
credentials.

## 2. Install prerequisites

- Git
- Python 3.11 or newer
- Ollama for the local answer model
- Chrome or Chromium for the extension
- Node.js 22 only if changing or rebuilding the React portal

macOS/Linux:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e ".[dev]"
cp .env.collaborator.example .env
ollama pull gemma4:e2b
```

Windows PowerShell:

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
Copy-Item .env.collaborator.example .env
ollama pull gemma4:e2b
```

The first database rebuild also downloads the pinned multilingual E5 embedder
and BGE reranker. These are large model downloads; later runs reuse the local
cache.

## 3. Restore or build the local database

If the database ZIP was sent with the project:

```bash
python scripts/local_db.py import /path/to/ritaj-local-db.zip
python scripts/local_db.py extension
python scripts/local_db.py status
```

For the all-from-source path:

```bash
python scripts/local_db.py setup
```

`setup` keeps an existing `.env`, builds the development database under
`.local/qdrant/`, publishes a local unverified artifact under `.local/corpus/`,
and creates `.local/chrome-extension/` configured for `127.0.0.1:8000`.

Nothing in this workflow can inherit a Qdrant Cloud URL or API key:
`scripts/local_db.py` forces embedded mode and clears both values in the child
process.

## 4. Run and test

Start Ollama, then:

```bash
python scripts/local_db.py serve
```

Open:

- Portal: <http://127.0.0.1:8000>
- Readiness: <http://127.0.0.1:8000/ready>
- Admin/retrieval inspection: <http://127.0.0.1:8000/admin>

For Chrome, open `chrome://extensions`, enable Developer mode, choose **Load
unpacked**, and select `.local/chrome-extension/`. Do not load the tracked
`chrome-extension/` for local testing; that is the release copy and calls the
hosted service.

Run the model-free verification suite:

```bash
pytest -q
node --test chrome-extension/navigation.test.mjs chrome-extension/links.test.mjs chrome-extension/transport.test.mjs
python scripts/check_corpus_policy.py
python scripts/eval_release.py
```

The release forms of two checks are expected to fail until real Ritaj sources
are approved: `check_corpus_policy.py --release` and
`eval_release.py --gate`.

## 5. Improve the answers

1. Record a failing question, expected answer, correct source document and
   language. Never tune against an anecdote without keeping it as a regression
   case.
2. Correct or extend the relevant file in `data/quarantine/` for local
   development. Keep facts atomic, retain useful Markdown headings, and remove
   every `SAMPLE` placeholder that should not be retrieved.
3. Stop the local backend. Embedded Qdrant holds a file lock while serving.
4. Rebuild and verify:

   ```bash
   python scripts/local_db.py rebuild
   python scripts/local_db.py status
   pytest -q
   ```

5. Use the admin Retrieval and Calibration views to inspect dense recall,
   BM25, fusion and reranker scores. If a chunking setting changes, rebuild the
   index. If a retrieval threshold changes, add positive and negative cases so
   the change does not merely trade one failure for another.
6. Add the question to an evaluation set. Development cases can extend
   `ritaj.evaluation.GOLDEN`; release evidence belongs in
   `data/eval/release_set.yaml` only after an approved corpus exists.

To transfer the updated database without making the other collaborator download
the embedding model again:

```bash
python scripts/local_db.py export --output artifacts/ritaj-local-db.zip
```

The recipient imports it with `--replace` only when replacing existing local
state is intended. The script first moves the old database to
`.local/backups/<timestamp>/`, so the operation is recoverable.

## 6. Commit and share changes

Commit source documents, code, tests and calibration rationale. Do not commit
`.local/`, `artifacts/`, `.env*` (except the example), chat logs or model caches.

```bash
git status --short
git add data/quarantine data/eval src tests scripts docs *.md
git commit -m "improve local corpus and retrieval quality"
git push origin collaboration/local-rag-handoff
```

To create a fresh secret-safe full handoff archive:

```bash
python scripts/local_db.py export
python scripts/package_collaborator.py
```

The package builder uses Git's tracked/non-ignored file list and explicitly
rejects real environment files and generated private directories.
