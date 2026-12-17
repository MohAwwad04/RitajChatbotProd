#!/usr/bin/env python3
"""Save the admin accounts' bcrypt hashes into an env file, so deploys work.

`scripts/set_admins.py` writes ADMIN_USERS straight to the Space and never
shows the hash, so the deploying shell's env file goes without it. Then
`deploy_space.py` refuses to run (it requires ADMIN_USERS). Putting any other
value there would be worse: the deploy would push it and lock the real admin
out.

This script closes that gap without the password ever leaving this machine
except as a login check:

  1. Prompts for each admin username and password (typing is hidden).
  2. Checks each one by logging in to the live Space (`POST /admin/login`), so
     a typo can never become the hash the next deploy pushes. Use --no-verify
     only when the Space is down; then the password is asked twice instead.
  3. Hashes locally with the server's own hash_password, and writes
     `export ADMIN_USERS='user:hash,...'` into the env file. It replaces the
     active ADMIN_USERS line, or adds one. Comments are kept, and nothing is
     printed except names.

bcrypt salts every hash, so the saved hash differs from the Space's copy but
accepts the same password. A deploy pushing it changes nothing for the admin.

List EVERY admin account: a deploy replaces the Space's list with exactly the
accounts saved here.

Usage:
    .venv/bin/python scripts/save_admin_hash.py --env-file /path/to/.env.local
"""
from __future__ import annotations

import argparse
import json
import os
import re
import stat
import sys
import tempfile
import urllib.error
import urllib.request
from getpass import getpass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from ritaj.adminauth import hash_password  # noqa: E402

SPACE_URL = "https://mohawwad04-ritaj-rag.hf.space"

# The active assignment only: `export ADMIN_USERS=...` or `ADMIN_USERS=...` at
# the start of a line. Commented-out history (`# ... ADMIN_USERS=`) is left as is.
_ACTIVE = re.compile(r"^(?:export\s+)?ADMIN_USERS=.*$", re.M)


class LoginRejected(Exception):
    """The Space answered, and the answer was no."""


def check_login(base_url: str, username: str, password: str, timeout: float = 30) -> None:
    """Log in to the live console. Returns on success; raises otherwise.

    The session token the Space returns is discarded: this is a check, not a
    sign-in.
    """
    body = json.dumps({"username": username, "password": password}).encode()
    req = urllib.request.Request(base_url.rstrip("/") + "/admin/login", data=body,
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            if resp.status != 200:
                raise LoginRejected(f"unexpected HTTP {resp.status}")
    except urllib.error.HTTPError as exc:
        reasons = {401: "wrong username or password",
                   404: "the Space has no admin accounts configured",
                   429: "too many attempts; wait a few minutes and try again"}
        raise LoginRejected(reasons.get(exc.code, f"HTTP {exc.code}")) from None


def update_env_text(text: str, admin_users: str) -> str:
    """Return `text` with exactly one active ADMIN_USERS line set to `admin_users`.

    Single quotes, because every bcrypt hash contains `$`, which a shell would
    otherwise expand when the file is sourced.
    """
    if "'" in admin_users:
        raise ValueError("ADMIN_USERS cannot contain a single quote")
    line = f"export ADMIN_USERS='{admin_users}'"
    matches = _ACTIVE.findall(text)
    if not matches:
        sep = "" if text.endswith("\n") or not text else "\n"
        return (f"{text}{sep}\n# Admin accounts (bcrypt hashes only), written by "
                f"scripts/save_admin_hash.py.\n{line}\n")
    first = True

    def replace(_match: re.Match) -> str:
        nonlocal first
        if first:
            first = False
            return line
        return "# superseded by the line above: " + _match.group(0)

    return _ACTIVE.sub(replace, text)


def write_preserving_mode(path: Path, text: str) -> None:
    """Replace the file atomically; keep its permissions (0600 when new)."""
    mode = stat.S_IMODE(path.stat().st_mode) if path.exists() else 0o600
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(text)
        os.chmod(tmp, mode)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def collect(base_url: str, verify: bool) -> list[str]:
    entries: list[str] = []
    seen: set[str] = set()
    print("Enter every admin account the Space should keep. Passwords are hidden.\n")
    while True:
        username = input(f"[{len(entries) + 1}] username"
                         f"{' (blank to finish)' if entries else ''}: ").strip()
        if not username:
            if entries:
                return entries
            print("  at least one account is needed")
            continue
        if ":" in username or "," in username or "'" in username:
            print("  username must not contain ':', ',' or a quote")
            continue
        if username in seen:
            print("  already entered")
            continue
        password = getpass("    password: ")
        if verify:
            try:
                check_login(base_url, username, password)
            except LoginRejected as exc:
                print(f"  login check failed: {exc}. Nothing saved for this account.")
                continue
            except (urllib.error.URLError, TimeoutError, OSError) as exc:
                sys.exit(f"Could not reach {base_url} to check the login ({exc}). "
                         "Nothing was written. Re-run later, or use --no-verify.")
            print("    login confirmed on the live Space")
        elif password != getpass("    confirm : "):
            print("  passwords do not match")
            continue
        seen.add(username)
        entries.append(f"{username}:{hash_password(password)}")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--env-file", type=Path, default=ROOT / ".env.local",
                    help="env file the deploy is sourced from (default: .env.local here)")
    ap.add_argument("--space-url", default=SPACE_URL,
                    help="where to check the login (default: the production Space)")
    ap.add_argument("--no-verify", action="store_true",
                    help="skip the live login check (asks for each password twice)")
    args = ap.parse_args()

    env_file: Path = args.env_file.expanduser()
    if not env_file.exists():
        sys.exit(f"{env_file} does not exist. Pass --env-file with the file you deploy from.")

    entries = collect(args.space_url, verify=not args.no_verify)
    write_preserving_mode(env_file, update_env_text(env_file.read_text(encoding="utf-8"),
                                                    ",".join(entries)))
    names = ", ".join(entry.split(":", 1)[0] for entry in entries)
    print(f"\nSaved ADMIN_USERS ({names}) to {env_file}.")
    print("Deploys can run again; they push this list, which keeps the same passwords.")


if __name__ == "__main__":
    main()
