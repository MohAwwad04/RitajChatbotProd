#!/usr/bin/env python3
"""Append a row to the extension release ledger — what left the repo, and when.

`release/extension-releases.json` answers the question that had no answer on
2026-09-06: *which build is in the Chrome Web Store, and what is in it?* The
manifest version alone cannot answer it, because a version string is only as
trustworthy as the discipline of bumping it, and `1.2.0` covered five different
extension trees.

Run this immediately after building a package you intend to submit:

    python scripts/package_extension.py --verify
    python scripts/record_extension_release.py

and again once the store review lands, to record the outcome:

    python scripts/record_extension_release.py --published 2026-09-10
    python scripts/record_extension_release.py --status rejected --note "…"

`payload_sha256` is the fingerprint the checks compare on. It is computed over
the file set and its bytes (extension_bundle.payload_digest), NOT over the zip,
so re-zipping with a different compression level does not read as a different
extension — and changing one line of `sidepanel.js` does.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from extension_bundle import payload_digest, resolve  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
EXT = ROOT / "chrome-extension"
LEDGER = ROOT / "release" / "extension-releases.json"
PACKAGE = ROOT / "ritaj-assistant-extension.zip"

STATUSES = ("built", "submitted", "published", "rejected", "withdrawn", "unknown")


def _git(*args: str) -> str:
    try:
        return subprocess.run(["git", *args], cwd=ROOT, capture_output=True,
                              text=True, check=True).stdout.strip()
    except (subprocess.CalledProcessError, FileNotFoundError):
        return ""


def load() -> dict:
    if not LEDGER.exists():
        return {"store_item_id": None, "store_listing_url": None, "releases": []}
    return json.loads(LEDGER.read_text(encoding="utf-8"))


def save(ledger: dict) -> None:
    LEDGER.parent.mkdir(parents=True, exist_ok=True)
    LEDGER.write_text(json.dumps(ledger, indent=2, ensure_ascii=False) + "\n",
                      encoding="utf-8")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--status", choices=STATUSES, default="built",
                    help="where this build got to (default: built)")
    ap.add_argument("--published", metavar="YYYY-MM-DD",
                    help="store approval date; implies --status published")
    ap.add_argument("--note", default="", help="anything a future reader needs")
    ap.add_argument("--store-item-id", help="set the store item id (once, at first submission)")
    args = ap.parse_args()

    version = json.loads((EXT / "manifest.json").read_text(encoding="utf-8"))["version"]
    names = resolve(EXT)
    payload = payload_digest(EXT, names)

    ledger = load()
    if args.store_item_id:
        ledger["store_item_id"] = args.store_item_id

    existing = next((r for r in ledger["releases"] if r["version"] == version), None)

    if existing:
        # Updating an existing row — the normal path for "the review came back".
        # Refuse if the payload moved: that is a different extension wearing the
        # same version number, which is the failure this ledger exists to make
        # impossible to commit by accident.
        if existing.get("payload_sha256") != payload:
            sys.exit(
                f"v{version} is already recorded with payload "
                f"{existing.get('payload_sha256', '?')[:12]}…, but the working tree "
                f"is {payload[:12]}….\n\nThese are different extensions with the "
                "same version string — exactly what happened to 1.2.0. Bump the "
                "version in chrome-extension/manifest.json and add a CHANGELOG "
                "section for it."
            )
        row = existing
    else:
        row = {
            "version": version,
            "built_from": _git("rev-parse", "--short", "HEAD") or None,
            "built_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat()
                        .replace("+00:00", "Z"),
            "package_sha256": (hashlib.sha256(PACKAGE.read_bytes()).hexdigest()
                               if PACKAGE.exists() else None),
            "payload_sha256": payload,
            "file_count": len(names),
            "store_status": "built",
            "published_at": None,
        }
        # The ledger itself is excluded: recording a release necessarily writes
        # to it, so counting it would mark every row dirty — including one
        # built from a clean, tagged tree. Anything ELSE uncommitted does mean
        # `built_from` fails to identify what was packaged.
        dirt = [line for line in _git("status", "--porcelain").splitlines()
                if LEDGER.name not in line]
        if dirt:
            row["dirty_tree"] = True
            row["_dirty"] = ("Built from an uncommitted tree — built_from does NOT "
                             "identify these contents. Do not submit this build.")
        ledger["releases"].insert(0, row)

    row["store_status"] = "published" if args.published else args.status
    if args.published:
        row["published_at"] = args.published
    if args.note:
        row["note"] = args.note

    save(ledger)
    print(f"Recorded v{version}  status={row['store_status']}  "
          f"payload={payload[:12]}…  {len(names)} files")
    print(f"  {LEDGER.relative_to(ROOT)}")
    if row.get("dirty_tree"):
        print("  WARNING: the tree was dirty — this row cannot be reproduced from a commit.")


if __name__ == "__main__":
    main()
