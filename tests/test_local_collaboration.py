from __future__ import annotations

import importlib.util
import json
import zipfile
from pathlib import Path

import pytest

from ritaj import api, config
from ritaj.config import settings

ROOT = Path(__file__).resolve().parents[1]


def _load_script(name: str):
    path = ROOT / "scripts" / name
    spec = importlib.util.spec_from_file_location(path.stem, path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader
    spec.loader.exec_module(module)
    return module


def test_local_environment_cannot_inherit_cloud_database_credentials(monkeypatch):
    local_db = _load_script("local_db.py")
    monkeypatch.setenv("QDRANT_MODE", "remote")
    monkeypatch.setenv("QDRANT_URL", "https://cloud.example")
    monkeypatch.setenv("QDRANT_API_KEY", "top-secret")

    env = local_db.local_env()
    assert env["QDRANT_MODE"] == "embedded"
    assert env["QDRANT_URL"] == ""
    assert env["QDRANT_API_KEY"] == ""
    assert env["QDRANT_PATH"].endswith("/.local/qdrant")
    assert env["CORPUS_ROOT"].endswith("/.local/corpus")
    assert env["CHAT_LOG_MODE"] == "aggregate"
    assert env["LOCAL_DEV_SOURCE_DIR"].endswith("/data/local_observed")


def test_local_corpus_records_only_observed_route_files():
    build_index = _load_script("build_index.py")
    observed = ROOT / "data" / "local_observed"
    if not observed.is_dir():
        pytest.skip("signed-in browser notes are local-only and not committed")
    records = build_index.development_sources(str(observed))
    assert len(records) >= 20
    assert all(record["path"].startswith("live_route_") for record in records)
    assert all(len(record["sha256"]) == 64 for record in records)
    assert not any("2025" in record["path"] for record in records)


def test_local_extension_copy_targets_localhost_without_mutating_release(tmp_path, monkeypatch):
    local_db = _load_script("local_db.py")
    monkeypatch.setattr(local_db, "LOCAL", tmp_path)
    monkeypatch.setattr(local_db, "LOCAL_EXTENSION", tmp_path / "chrome-extension")

    release_manifest = (ROOT / "chrome-extension" / "manifest.json").read_bytes()
    release_config = (ROOT / "chrome-extension" / "config.js").read_bytes()
    local_db.build_extension("http://127.0.0.1:8123")

    manifest = json.loads((local_db.LOCAL_EXTENSION / "manifest.json").read_text())
    config = (local_db.LOCAL_EXTENSION / "config.js").read_text()
    assert manifest["host_permissions"] == ["http://127.0.0.1:8123/*"]
    assert "(local)" in manifest["name"]
    assert 'const BASE_URL = "http://127.0.0.1:8123"' in config
    assert (ROOT / "chrome-extension" / "manifest.json").read_bytes() == release_manifest
    assert (ROOT / "chrome-extension" / "config.js").read_bytes() == release_config


def test_database_archive_rejects_path_traversal(tmp_path):
    local_db = _load_script("local_db.py")
    archive = tmp_path / "bad.zip"
    with zipfile.ZipFile(archive, "w") as zf:
        zf.writestr("metadata.json", '{"schema": 1, "collection": "ritaj"}')
        zf.writestr("../escape", "bad")
    with zipfile.ZipFile(archive) as zf:
        try:
            local_db._safe_members(zf)
        except SystemExit as exc:
            assert "Unsafe archive path" in str(exc)
        else:
            raise AssertionError("path traversal archive was accepted")


def test_collaborator_packager_refuses_real_environment_files():
    package = _load_script("package_collaborator.py")
    try:
        package._safe_relative(ROOT / ".env")
    except ValueError as exc:
        assert "environment file" in str(exc) or "private" in str(exc)
    else:
        raise AssertionError(".env was accepted for packaging")

    assert package._safe_relative(ROOT / ".env.example") == ".env.example"
    assert package._safe_relative(ROOT / ".env.collaborator.example") == ".env.collaborator.example"


def test_codex_handoff_forbids_hardcoded_answer_fixes():
    brief = (ROOT / "START_HERE_FOR_CODEX.md").read_text(encoding="utf-8").lower()
    assert "do not hardcode" in brief
    assert "edit qdrant" in brief
    assert "change code only" in brief
    assert "regression" in brief


def test_dashboard_rebuild_refuses_remote_alias_mode(monkeypatch):
    monkeypatch.setattr(settings, "qdrant_mode", "remote")
    monkeypatch.setattr(settings, "qdrant_alias", "ritaj_current")
    with pytest.raises(api.HTTPException) as caught:
        api.admin_train()
    assert caught.value.status_code == 409
    assert "versioned corpus" in caught.value.detail


def test_dashboard_rebuild_allows_local_embedded_mode(monkeypatch):
    monkeypatch.setattr(settings, "qdrant_mode", "embedded")
    monkeypatch.setattr(settings, "qdrant_alias", "")
    monkeypatch.setattr(api.ingest, "build_index", lambda: 17)
    result = api.admin_train()
    assert result["chunks_indexed"] == 17
    assert config.qdrant_mode() == "embedded"
