"""Regenerate a published artifact's embedded `qdrant/` store with the LOCKED client.

Why this exists: `data/corpus/20261009-2f25d5a664/qdrant/meta.json` was written
by a newer qdrant-client than `requirements.lock.txt` pins (it carries `memory`
and `payload` collection fields). With the pinned `qdrant-client==1.18.0`,
restoring that artifact into an empty embedded store fails at open with
`ValidationError: ... for CreateCollection`. Production reads a remote Qdrant
and never noticed; local development, CI restore checks and the documented
embedded fallback host all break on it.

This re-embeds the artifact's own `chunks.jsonl` (the exact text and metadata
that were indexed, same ids) with the pinned embedder, writes a fresh embedded
store with the pinned client, verifies the point count against the manifest,
and swaps it in. The corpus version, `chunks.jsonl` and `manifest.json` are not
touched — the manifest hashes the sources, not the store — so nothing that
names this version changes meaning.

Usage:
    python scripts/rebuild_artifact_store.py              # CURRENT artifact
    python scripts/rebuild_artifact_store.py --version V  # a specific one
    python scripts/rebuild_artifact_store.py --check      # only test that it restores
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))


def _embedded_env(path: Path) -> None:
    # Must run before ritaj.config is imported: settings are read at import.
    # Never inherit a cloud store from the operator's shell.
    os.environ["QDRANT_MODE"] = "embedded"
    os.environ["QDRANT_PATH"] = str(path)
    os.environ["QDRANT_URL"] = ""
    os.environ["QDRANT_API_KEY"] = ""
    os.environ.setdefault("ENVIRONMENT", "development")


def _restores(store: Path, expected: int) -> tuple[bool, str]:
    """Open a COPY of `store` with the installed client and count its points."""
    from qdrant_client import QdrantClient  # noqa: PLC0415

    with tempfile.TemporaryDirectory() as tmp:
        probe = Path(tmp) / "qdrant"
        shutil.copytree(store, probe)
        try:
            client = QdrantClient(path=str(probe))
            names = [c.name for c in client.get_collections().collections]
            counts = {n: client.count(n).count for n in names}
            client.close()
        except Exception as exc:  # noqa: BLE001 — the failure IS the finding
            return False, f"{type(exc).__name__}: {str(exc).splitlines()[0]}"
    total = sum(counts.values())
    return total == expected, f"collections={counts} expected={expected}"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--version", help="artifact version (default: data/corpus/CURRENT)")
    ap.add_argument("--check", action="store_true", help="only report whether it restores")
    args = ap.parse_args()

    work = Path(tempfile.mkdtemp(prefix="ritaj-artifact-"))
    _embedded_env(work / "qdrant")

    from ritaj import corpus, ingest, vectorstore  # noqa: PLC0415 — after env

    version = args.version or corpus.current_version()
    artifact = corpus.artifact_dir(version) if version else None
    if artifact is None:
        print(f"no artifact for version {version!r}")
        return 1
    manifest = json.loads((artifact / "manifest.json").read_text(encoding="utf-8"))
    expected = int(manifest["chunks"])

    ok, detail = _restores(artifact / "qdrant", expected)
    print(f"{version}: restores with installed client: {'yes' if ok else 'NO'} ({detail})")
    if args.check:
        return 0 if ok else 1

    rows = [json.loads(line) for line in
            (artifact / "chunks.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()]
    if len(rows) != expected:
        print(f"chunks.jsonl has {len(rows)} rows but the manifest says {expected}; refusing")
        return 1
    written = ingest._write([(r["id"], r["text"], r["metadata"]) for r in rows])
    vectorstore.close()

    ok, detail = _restores(work / "qdrant", expected)
    if written != expected or not ok:
        print(f"rebuilt store failed verification ({detail}); artifact left unchanged")
        return 1

    staged = artifact / "qdrant.new"
    shutil.rmtree(staged, ignore_errors=True)
    shutil.copytree(work / "qdrant", staged)
    shutil.rmtree(artifact / "qdrant")
    staged.rename(artifact / "qdrant")
    shutil.rmtree(work, ignore_errors=True)
    print(f"{version}: qdrant/ regenerated with the locked client ({detail})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
