#!/usr/bin/env python3
"""Create a secret-safe source + local-database handoff ZIP.

The source list comes from Git rather than a broad directory walk, so ignored
secrets, virtual environments, chat logs, model caches and personal deployment
notes cannot enter the archive by accident. A database ZIP produced by
scripts/local_db.py is nested under database/.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import zipfile
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).resolve().parents[1]

FORBIDDEN_PARTS = {
    ".git",
    ".venv",
    "node_modules",
    "qdrant_storage",
    ".local",
    "secrets",
}
FORBIDDEN_NAMES = {
    ".env",
    ".env.local",
    "chat_log.jsonl",
    "calibration.json",
    "OPERATOR-PASSWORD.txt",
}
SAFE_ENV_TEMPLATES = {".env.example", ".env.collaborator.example"}


def _git_files() -> list[Path]:
    result = subprocess.run(
        ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
        cwd=ROOT,
        check=True,
        capture_output=True,
    )
    return [ROOT / raw.decode() for raw in result.stdout.split(b"\0") if raw]


def _safe_relative(path: Path) -> str:
    relative = path.relative_to(ROOT)
    if relative.name in FORBIDDEN_NAMES or FORBIDDEN_PARTS.intersection(relative.parts):
        raise ValueError(f"refusing to package private/generated path: {relative}")
    if relative.name.startswith(".env") and relative.name not in SAFE_ENV_TEMPLATES:
        raise ValueError(f"refusing to package environment file: {relative}")
    return PurePosixPath(relative).as_posix()


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def build(database: Path, output: Path) -> None:
    database = database.expanduser().resolve()
    output = output.expanduser().resolve()
    if not database.is_file():
        raise SystemExit(
            f"Database archive not found: {database}\n"
            "Run `python scripts/local_db.py export --output <path>` first."
        )
    if not zipfile.is_zipfile(database):
        raise SystemExit(f"Database input is not a ZIP file: {database}")

    entries: list[tuple[str, bytes]] = []
    for path in _git_files():
        if not path.is_file():
            continue
        try:
            relative = _safe_relative(path)
        except ValueError as exc:
            raise SystemExit(str(exc)) from exc
        entries.append((f"ritaj-rag-chatbot/{relative}", path.read_bytes()))

    database_name = "database/ritaj-local-db.zip"
    entries.append((database_name, database.read_bytes()))
    # Put the Codex brief at archive root as well as inside the repository so it
    # is the first useful file after extraction, before any tool opens corpus
    # documents that may contain untrusted text.
    start_here = ROOT / "START_HERE_FOR_CODEX.md"
    entries.append(("START_HERE_FOR_CODEX.md", start_here.read_bytes()))
    checksums = {name: _sha256_bytes(content) for name, content in entries}

    def git(*args: str) -> str:
        return subprocess.run(
            ["git", *args], cwd=ROOT, check=True, capture_output=True, text=True
        ).stdout.strip()

    manifest = {
        "schema": 1,
        "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "git_commit": git("rev-parse", "HEAD"),
        "git_branch": git("branch", "--show-current"),
        "database": database_name,
        "warning": "The bundled database is unverified development data, not approved university content.",
        "files": checksums,
    }

    output.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for name, content in entries:
            zf.writestr(name, content)
        zf.writestr("BUNDLE_MANIFEST.json", json.dumps(manifest, indent=2) + "\n")
    print(f"Collaborator bundle: {output}")
    print(f"Files: {len(entries)} source/database entries; no ignored files included.")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--database",
        type=Path,
        default=ROOT / "artifacts" / "ritaj-local-db.zip",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=ROOT / "artifacts" / "ritaj-collaborator-bundle.zip",
    )
    args = parser.parse_args()
    build(args.database, args.output)


if __name__ == "__main__":
    main()
