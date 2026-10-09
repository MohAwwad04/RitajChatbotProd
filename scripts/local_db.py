#!/usr/bin/env python3
"""Manage the collaborator-only Ritaj database and local backend.

This script intentionally overrides every database-related environment value.
It cannot connect to Qdrant Cloud, even if a developer has production secrets
in their shell. Generated state lives under `.local/`, which is gitignored.

Commands:
    setup       create .env when absent, build the dev database and extension
    rebuild     re-index data/local_observed and publish a local dev artifact
    status      show the local artifact and Qdrant point count
    export      write a portable database ZIP (no secrets or chat logs)
    import      restore a database ZIP; --replace keeps a recoverable backup
    extension   build an unpacked Chrome extension targeting the local backend
    serve       run the backend on 127.0.0.1:8000
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
LOCAL = ROOT / ".local"
QDRANT = LOCAL / "qdrant"
CORPUS = LOCAL / "corpus"
LOCAL_EXTENSION = LOCAL / "chrome-extension"
ENV_TEMPLATE = ROOT / ".env.collaborator.example"
ENV_FILE = ROOT / ".env"
COLLECTION = "ritaj"
OBSERVED = ROOT / "data" / "local_observed"


def local_env() -> dict[str, str]:
    """Environment that is guaranteed to stay on this computer."""
    env = os.environ.copy()
    env.update({
        "ENVIRONMENT": "development",
        "NAVIGATION_ONLY": "1",
        "LOCAL_DEV_SOURCE_DIR": str(OBSERVED),
        "QDRANT_MODE": "embedded",
        "QDRANT_PATH": str(QDRANT),
        "QDRANT_URL": "",
        "QDRANT_API_KEY": "",
        "COLLECTION": COLLECTION,
        "QDRANT_COLLECTION_ALIAS": "",
        "CORPUS_ROOT": str(CORPUS),
        "REQUIRE_VERIFIED_CORPUS": "0",
        "ALLOW_INDEX_BUILD_ON_BOOT": "0",
        "STARTUP_INIT": "1",
        "CHAT_LOG_PATH": str(LOCAL / "chat_log.jsonl"),
        "CALIBRATION_PATH": str(LOCAL / "calibration.json"),
        "CHAT_LOG_MODE": "aggregate",
        "CHAT_LOG_RETENTION_DAYS": "7",
    })
    return env


def _run(args: list[str]) -> None:
    subprocess.run(args, cwd=ROOT, env=local_env(), check=True)


def _ensure_env() -> None:
    if ENV_FILE.exists():
        print("Keeping the existing .env file.")
        return
    shutil.copyfile(ENV_TEMPLATE, ENV_FILE)
    print("Created .env from .env.collaborator.example.")


def rebuild() -> None:
    LOCAL.mkdir(parents=True, exist_ok=True)
    reason = (
        "local collaborator database built from data/local_observed; development "
        "and evaluation only — not approved university content"
    )
    _run([
        sys.executable,
        str(ROOT / "scripts" / "build_index.py"),
        "--dev",
        "--dev-dir", str(OBSERVED),
        "--publish",
        "--unverified",
        reason,
    ])
    print("\nLocal database rebuilt. Stop a running local server before rebuilding.")


def _read_pointer() -> str | None:
    pointer = CORPUS / "CURRENT"
    if not pointer.exists():
        return None
    for line in pointer.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#"):
            return line
    return None


def _manifest() -> dict:
    version = _read_pointer()
    if not version:
        return {}
    path = CORPUS / version / "manifest.json"
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def status() -> int:
    version = _read_pointer()
    manifest = _manifest()
    print(f"Local root      : {LOCAL}")
    print(f"Corpus version  : {version or '(not built)'}")
    print(f"Verified        : {manifest.get('verified', '(unknown)')}")
    print(f"Manifest chunks : {manifest.get('chunks', '(unknown)')}")

    if not QDRANT.is_dir() or not any(QDRANT.iterdir()):
        print("Qdrant points   : (database not built)")
        return 1

    try:
        from qdrant_client import QdrantClient

        client = QdrantClient(path=str(QDRANT))
        try:
            points = client.count(COLLECTION).count if client.collection_exists(COLLECTION) else 0
        finally:
            client.close()
        print(f"Qdrant points   : {points}")
        return 0 if version and points else 1
    except Exception as exc:  # noqa: BLE001 - a useful local diagnostic
        print(f"Qdrant points   : unavailable ({type(exc).__name__}: {exc})")
        print("If the backend is running, stop it first; embedded Qdrant uses a file lock.")
        return 1


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for block in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def export_database(output: Path) -> None:
    if status() != 0:
        raise SystemExit("Build a healthy local database before exporting it.")

    output = output.expanduser().resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    if output == ROOT or ROOT in output.parents and output.is_dir():
        raise SystemExit("The export target must be a ZIP file, not a directory.")

    files: list[tuple[Path, str]] = []
    for source, prefix in ((QDRANT, "qdrant"), (CORPUS, "corpus")):
        for path in sorted(p for p in source.rglob("*") if p.is_file()):
            files.append((path, f"{prefix}/{path.relative_to(source).as_posix()}"))

    metadata = {
        "schema": 1,
        "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "collection": COLLECTION,
        "corpus_version": _read_pointer(),
        "verified": False,
        "warning": "Development corpus only; observed route notes are unapproved.",
        "files": {arc: _sha256(path) for path, arc in files},
    }
    with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("metadata.json", json.dumps(metadata, indent=2) + "\n")
        for path, arcname in files:
            zf.write(path, arcname)
    print(f"Exported local database: {output}")


def _safe_members(zf: zipfile.ZipFile) -> list[zipfile.ZipInfo]:
    allowed_roots = {"qdrant", "corpus"}
    members = zf.infolist()
    for info in members:
        path = PurePosixPath(info.filename)
        if path.is_absolute() or ".." in path.parts:
            raise SystemExit(f"Unsafe archive path: {info.filename}")
        if info.filename == "metadata.json":
            continue
        if not path.parts or path.parts[0] not in allowed_roots:
            raise SystemExit(f"Unexpected archive member: {info.filename}")
        if (info.external_attr >> 16) & 0o170000 == 0o120000:
            raise SystemExit(f"Symlinks are not allowed in a database archive: {info.filename}")
    return members


def import_database(archive: Path, replace: bool) -> None:
    archive = archive.expanduser().resolve()
    if not archive.is_file():
        raise SystemExit(f"Database archive not found: {archive}")

    LOCAL.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(archive) as zf:
        members = _safe_members(zf)
        try:
            metadata = json.loads(zf.read("metadata.json"))
        except (KeyError, ValueError) as exc:
            raise SystemExit(f"Invalid database archive metadata: {exc}") from exc
        if metadata.get("schema") != 1 or metadata.get("collection") != COLLECTION:
            raise SystemExit("This archive is not a supported Ritaj local database.")

        for name, expected in (metadata.get("files") or {}).items():
            try:
                actual = hashlib.sha256(zf.read(name)).hexdigest()
            except KeyError as exc:
                raise SystemExit(f"Archive is missing {name}") from exc
            if actual != expected:
                raise SystemExit(f"Checksum mismatch for {name}")

        occupied = [p for p in (QDRANT, CORPUS) if p.exists() and any(p.iterdir())]
        if occupied and not replace:
            joined = ", ".join(str(p) for p in occupied)
            raise SystemExit(f"Local data already exists at {joined}; pass --replace to back it up.")

        with tempfile.TemporaryDirectory(prefix="ritaj-db-", dir=LOCAL) as tmp:
            staging = Path(tmp)
            zf.extractall(staging, members=members)
            if not (staging / "qdrant").is_dir() or not (staging / "corpus" / "CURRENT").is_file():
                raise SystemExit("Archive has no Qdrant directory or corpus/CURRENT pointer.")

            backup: Path | None = None
            if occupied:
                stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
                backup = LOCAL / "backups" / stamp
                backup.mkdir(parents=True, exist_ok=False)
                for current in occupied:
                    shutil.move(str(current), backup / current.name)

            shutil.move(str(staging / "qdrant"), QDRANT)
            shutil.move(str(staging / "corpus"), CORPUS)
            if backup:
                print(f"Previous local database moved to: {backup}")

    print(f"Imported local database from: {archive}")


def build_extension(base_url: str) -> None:
    parsed = urlsplit(base_url)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname or parsed.username:
        raise SystemExit("--base-url must be an http(s) origin such as http://127.0.0.1:8000")
    base_url = base_url.rstrip("/")

    source = ROOT / "chrome-extension"
    if LOCAL_EXTENSION.exists():
        shutil.rmtree(LOCAL_EXTENSION)
    LOCAL_EXTENSION.mkdir(parents=True)

    sys.path.insert(0, str(ROOT / "scripts"))
    from extension_bundle import resolve

    for relative in resolve(source):
        target = LOCAL_EXTENSION / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source / relative, target)

    config_path = LOCAL_EXTENSION / "config.js"
    config_text = config_path.read_text(encoding="utf-8")
    config_text, replacements = re.subn(
        r"const BASE_URL = ['\"][^'\"]+['\"]",
        f"const BASE_URL = {json.dumps(base_url)}",
        config_text,
        count=1,
    )
    if replacements != 1:
        raise SystemExit("Could not patch BASE_URL in the local extension copy.")
    config_path.write_text(config_text, encoding="utf-8")

    manifest_path = LOCAL_EXTENSION / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["name"] = manifest["name"] + " (local)"
    manifest["short_name"] = manifest.get("short_name", "Ritaj Assistant") + " Local"
    manifest["host_permissions"] = [base_url + "/*"]
    manifest_path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"Local extension built at: {LOCAL_EXTENSION}")
    print(f"Load that directory unpacked in chrome://extensions (backend: {base_url}).")


def serve(host: str, port: int) -> None:
    if status() != 0:
        raise SystemExit("Local database is not ready. Run `python scripts/local_db.py setup` first.")
    try:
        _run([
            sys.executable,
            "-m",
            "uvicorn",
            "ritaj.api:app",
            "--app-dir",
            "src",
            "--host",
            host,
            "--port",
            str(port),
        ])
    except KeyboardInterrupt:
        print("\nLocal backend stopped.")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("setup", help="create local config, database and extension")
    sub.add_parser("rebuild", help="re-index the editable development documents")
    sub.add_parser("status", help="show the local corpus and point count")

    export_parser = sub.add_parser("export", help="write a portable database ZIP")
    export_parser.add_argument(
        "--output",
        type=Path,
        default=ROOT / "artifacts" / "ritaj-local-db.zip",
    )

    import_parser = sub.add_parser("import", help="restore a portable database ZIP")
    import_parser.add_argument("archive", type=Path)
    import_parser.add_argument(
        "--replace",
        action="store_true",
        help="move existing local data to .local/backups before restoring",
    )

    extension_parser = sub.add_parser("extension", help="build the local unpacked extension")
    extension_parser.add_argument("--base-url", default="http://127.0.0.1:8000")

    serve_parser = sub.add_parser("serve", help="run the local backend")
    serve_parser.add_argument("--host", default="127.0.0.1")
    serve_parser.add_argument("--port", type=int, default=8000)

    args = parser.parse_args()
    if args.command == "setup":
        _ensure_env()
        rebuild()
        build_extension("http://127.0.0.1:8000")
        status()
    elif args.command == "rebuild":
        rebuild()
    elif args.command == "status":
        raise SystemExit(status())
    elif args.command == "export":
        export_database(args.output)
    elif args.command == "import":
        import_database(args.archive, args.replace)
    elif args.command == "extension":
        build_extension(args.base_url)
    elif args.command == "serve":
        serve(args.host, args.port)


if __name__ == "__main__":
    main()
