"""scripts/save_admin_hash.py: the env-file edit, the hash, and the login check.

The failure this script exists to prevent is a deploy pushing an ADMIN_USERS
value that does not match the admin's password. So the tests check what a
shell actually reads back from the file, that the server's own verifier
accepts the saved hash, and that a rejected login check is reported as one.
"""
import json
import os
import stat
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import save_admin_hash as sah  # noqa: E402

from ritaj import adminauth  # noqa: E402

RETIRED = "# retired (old account): export ADMIN_USERS='old:$2b$12$abc'"


def _sourced_value(path: Path) -> str:
    """What `set -a; . file` gives a deploying shell."""
    out = subprocess.run(["bash", "-c", f'set -a; . "{path}"; printf %s "$ADMIN_USERS"'],
                         capture_output=True, text=True, check=True)
    return out.stdout


def test_appends_when_no_active_line_and_keeps_comments():
    text = f"export LLM_MODEL=qwen3:0.6b\n{RETIRED}\n"
    out = sah.update_env_text(text, "shawahneh:HASH")
    assert RETIRED in out
    assert out.count("export ADMIN_USERS='shawahneh:HASH'") == 1
    assert out.startswith("export LLM_MODEL=qwen3:0.6b\n")


def test_replaces_the_active_line_and_retires_duplicates():
    text = "export ADMIN_USERS='a:1'\nFOO=1\nADMIN_USERS=b:2\n"
    out = sah.update_env_text(text, "new:3")
    assert out.splitlines()[0] == "export ADMIN_USERS='new:3'"
    assert "# superseded by the line above: ADMIN_USERS=b:2" in out
    assert "FOO=1" in out


def test_a_shell_reads_back_the_exact_hash(tmp_path):
    hashed = adminauth.hash_password("correct horse battery")
    assert "$" in hashed  # the reason for single quotes
    env = tmp_path / ".env.local"
    env.write_text(f"export X=1\n{RETIRED}\n")
    sah.write_preserving_mode(env, sah.update_env_text(env.read_text(), f"admin:{hashed}"))
    value = _sourced_value(env)
    assert value == f"admin:{hashed}"
    assert adminauth.verify_password("correct horse battery", value.split(":", 1)[1])
    assert not adminauth.verify_password("wrong", value.split(":", 1)[1])


def test_server_parses_a_multi_account_value(monkeypatch):
    value = f"a:{adminauth.hash_password('pw-one-123')},b:{adminauth.hash_password('pw-two-456')}"
    # load_users reads the settings object, which is loaded once at import.
    monkeypatch.setattr(adminauth.settings, "admin_users", value)
    users = adminauth.load_users()
    assert set(users) == {"a", "b"}
    assert adminauth.verify_password("pw-two-456", users["b"])


def test_write_keeps_file_permissions(tmp_path):
    env = tmp_path / ".env.local"
    env.write_text("A=1\n")
    os.chmod(env, 0o600)
    sah.write_preserving_mode(env, "A=2\n")
    assert stat.S_IMODE(env.stat().st_mode) == 0o600
    assert env.read_text() == "A=2\n"


def test_rejects_a_quote_in_the_value():
    with pytest.raises(ValueError):
        sah.update_env_text("", "a'b:hash")


class _FakeLogin(BaseHTTPRequestHandler):
    def do_POST(self):  # noqa: N802 — http.server's naming
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        ok = self.path == "/admin/login" and body == {"username": "admin", "password": "right-pass"}
        self.send_response(200 if ok else 401)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(b'{"token":"t"}' if ok else b'{"detail":"invalid"}')

    def log_message(self, *args):
        pass


@pytest.fixture
def fake_space():
    server = HTTPServer(("127.0.0.1", 0), _FakeLogin)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_port}"
    server.shutdown()


def test_login_check_accepts_the_right_password(fake_space):
    sah.check_login(fake_space, "admin", "right-pass")


def test_login_check_reports_a_wrong_password(fake_space):
    with pytest.raises(sah.LoginRejected, match="wrong username or password"):
        sah.check_login(fake_space, "admin", "typo")
