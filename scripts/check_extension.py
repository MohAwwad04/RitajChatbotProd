#!/usr/bin/env python3
"""CI gate: the extension asks for no more than it needs, and its allowlist matches.

Chrome Web Store policy requires minimal permissions and accurate disclosure.
Three failures this catches, all of which would ship an extension whose
behaviour contradicts its listing:

  1. **A prohibited permission.** `tabs`, `scripting`, `webRequest`,
     `<all_urls>` or Ritaj host access would let the extension read the
     student's page. The privacy policy says it does not, so requesting one
     makes the policy false — and Chrome states that creating or navigating a
     tab does not need `tabs` in the first place.
  2. **Allowlist drift.** chrome-extension/navigation.js hardcodes the
     permitted paths on purpose: an independent check that read its allowlist
     from the response it is checking would not be independent. Duplication has
     to be verified, or it silently rots.
  3. **Leftover popup wiring.** A `default_popup` alongside a side panel means
     the icon still opens a popup and the panel is dead code.
  4. **An incomplete package.** The packaging allowlist named seven files while
     `sidepanel.js` imported eleven, so every archive built between 2026-08-20
     and 2026-09-06 installed a side panel that died on its first `import`. A
     zip cannot be checked for a file nobody knew to look for, so the file set
     is computed from the manifest and compared against the reviewed list.
  5. **An unrecorded or reused version.** `1.2.0` covered five different
     extension trees, so "which build is in the store?" had no answer. Every
     manifest version must have a CHANGELOG section, and a version already in
     the release ledger may not be re-used for different contents.
  6. **A store-rejected description.** Chrome limits the manifest description
     to 132 characters; validate that locally instead of discovering it during
     an upload.

Usage: python scripts/check_extension.py
"""

from __future__ import annotations

import json
import base64
import hashlib
import re
import subprocess
import sys
from pathlib import Path
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parents[1]
EXT = ROOT / "chrome-extension"
CHANGELOG = EXT / "CHANGELOG.md"
LEDGER = ROOT / "release" / "extension-releases.json"
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from extension_bundle import BundleError, payload_digest, resolve  # noqa: E402
from package_extension import DECLARED  # noqa: E402
from ritaj import source_policy  # noqa: E402

# Permissions that would contradict the privacy disclosure, and why.
PROHIBITED = {
    "tabs": "reads tab URLs/titles; creating or navigating a tab does not need it",
    "scripting": "injects code into pages — the extension does not read pages",
    "activeTab": "grants page access on click; not needed for navigation-only",
    "webRequest": "observes network traffic",
    "webNavigation": "observes browsing activity",
    "cookies": "reads cookies — explicitly out of scope",
    "history": "reads browsing history",
    "bookmarks": "unrelated to the product",
    "downloads": "unrelated to the product",
    "management": "unrelated to the product",
    "debugger": "unrelated to the product",
    "<all_urls>": "blanket host access",
}

ALLOWED_PERMISSIONS = {"storage"}
MAX_DESCRIPTION_CHARS = 132


def check_manifest() -> int:
    errors = 0
    path = EXT / "manifest.json"
    manifest = json.loads(path.read_text(encoding="utf-8"))

    # Local unpacked tests must use the same origin as the Store item. Chrome
    # derives the extension ID from the public key's SHA-256 nibbles; the
    # backend CORS policy admits that ID only. A wrong/missing key otherwise
    # yields a popup that works offline but silently fails on live RAG queries.
    key = manifest.get("key", "")
    try:
        digest = hashlib.sha256(base64.b64decode(key, validate=True)).digest()[:16]
        derived_id = "".join(chr(97 + nibble) for byte in digest
                             for nibble in (byte >> 4, byte & 15))
        expected_id = json.loads(LEDGER.read_text(encoding="utf-8"))["store_item_id"]
        if derived_id != expected_id:
            print("  ERROR manifest public key derives a different Store item ID")
            errors += 1
    except (ValueError, KeyError, OSError, json.JSONDecodeError):
        print("  ERROR manifest public key or Store item ID is missing/invalid")
        errors += 1

    if manifest.get("manifest_version") != 3:
        print("  ERROR manifest_version must be 3")
        errors += 1

    description = manifest.get("description", "")
    if not description:
        print("  ERROR manifest description is missing")
        errors += 1
    elif len(description) > MAX_DESCRIPTION_CHARS:
        print(f"  ERROR manifest description is {len(description)} characters; "
              f"Chrome Web Store allows at most {MAX_DESCRIPTION_CHARS}")
        errors += 1

    action = manifest.get("action", {})
    if not action.get("default_popup"):
        print("  ERROR action.default_popup is missing")
        errors += 1
    elif not (EXT / action["default_popup"]).is_file():
        print("  ERROR action.default_popup does not exist")
        errors += 1
    if manifest.get("side_panel") or "sidePanel" in manifest.get("permissions", []):
        print("  ERROR stale side panel wiring remains")
        errors += 1

    worker = manifest.get("background", {}).get("service_worker")
    if not worker:
        print("  ERROR background.service_worker is missing")
        errors += 1
    elif not (EXT / worker).is_file():
        print(f"  ERROR service worker {worker} does not exist")
        errors += 1

    permissions = set(manifest.get("permissions", []))
    for permission in sorted(permissions):
        if permission in PROHIBITED:
            print(f"  ERROR prohibited permission {permission!r}: {PROHIBITED[permission]}")
            errors += 1
        elif permission not in ALLOWED_PERMISSIONS:
            print(f"  ERROR undeclared permission {permission!r} — add it to "
                  "ALLOWED_PERMISSIONS here and to the store justification first")
            errors += 1

    for host in manifest.get("host_permissions", []):
        if host in PROHIBITED or host == "<all_urls>":
            print(f"  ERROR blanket host permission {host!r}")
            errors += 1
        if "ritaj.birzeit.edu" in host:
            print(f"  ERROR host permission on Ritaj ({host!r}) — the extension opens "
                  "Ritaj pages but must not be able to read them")
            errors += 1

    if not errors:
        print(f"  manifest OK — v{manifest['version']}, "
              f"permissions {sorted(permissions)}, "
              f"hosts {manifest.get('host_permissions', [])}")
    return errors


def check_allowlist_matches_registry() -> int:
    """navigation.js's hardcoded paths must cover exactly the registry's."""
    import yaml

    records = yaml.safe_load((ROOT / "data" / "navigation.yaml").read_text(encoding="utf-8")) or []
    registry_paths = set()
    for record in records:
        destination = record.get("destination", "")
        path = urlparse(destination).path or "/"
        if len(path) > 1:
            path = path.rstrip("/")
        registry_paths.add(path)

    source = (EXT / "navigation.js").read_text(encoding="utf-8")
    block = re.search(r"ALLOWED_PATHS\s*=\s*new Set\(\[(.*?)\]\)", source, re.S)
    if not block:
        print("  ERROR could not find ALLOWED_PATHS in navigation.js")
        return 1
    js_paths = set(re.findall(r"'([^']*)'", block.group(1)))

    errors = 0
    for missing in sorted(registry_paths - js_paths):
        print(f"  ERROR registry path {missing!r} is not in navigation.js ALLOWED_PATHS")
        errors += 1
    for extra in sorted(js_paths - registry_paths):
        print(f"  ERROR navigation.js allows {extra!r}, which no registry action uses")
        errors += 1
    if not errors:
        print(f"  allowlist OK — {len(js_paths)} path(s) match data/navigation.yaml")
    return errors


def check_request_limits_match() -> int:
    """The extension's declared message limit must equal the server's.

    Three sources once disagreed: MAX_MESSAGE_CHARS said 2000 and nothing read
    it, the request schema said 8000, and the extension had no limit at all. The
    panel refuses locally so a student gets a sentence instead of a 422 — which
    is only an improvement while the two numbers agree.
    """
    sys.path.insert(0, str(ROOT / "src"))
    from ritaj.config import settings  # noqa: PLC0415

    source = (EXT / "config.js").read_text(encoding="utf-8")
    match = re.search(r"MAX_MESSAGE_CHARS\s*=\s*(\d+)", source)
    if not match:
        print("  ERROR chrome-extension/config.js does not declare MAX_MESSAGE_CHARS")
        return 1
    declared = int(match.group(1))
    if declared != settings.max_message_chars:
        print(f"  ERROR config.js MAX_MESSAGE_CHARS={declared} but the server's "
              f"max_message_chars={settings.max_message_chars}")
        return 1
    print(f"  request limits OK — both sides agree on {declared} characters")
    return 0


def check_no_stale_references() -> int:
    """No file still points at the removed popup, and no remote script is loaded."""
    errors = 0
    for path in sorted(EXT.rglob("*")):
        if path.suffix.lower() not in {".js", ".html", ".css", ".json"}:
            continue
        text = path.read_text(encoding="utf-8", errors="ignore")
        rel = path.relative_to(ROOT)
        if re.search(r"\bpopup\.(js|css|html)\b", text):
            print(f"  ERROR {rel} still references the removed popup files")
            errors += 1
        # A strict CSP is the default for MV3, but an http(s) src in markup is
        # worth catching before a reviewer does.
        for match in re.finditer(r'(?:src|href)\s*=\s*["\'](https?://[^"\']+)', text):
            print(f"  ERROR {rel} loads a remote resource: {match.group(1)}")
            errors += 1
    if not errors:
        print("  no stale popup references, no remote resources")
    return errors


def check_bundled_actions_current() -> int:
    """The offline registry the extension ships must match data/navigation.yaml.

    chrome-extension/actions.generated.js is what the page-finder falls back to
    when the backend is unreachable, so a stale copy would keep offering a
    destination after it was withdrawn — precisely defeating the server-side
    kill switch that exists so a bad URL can be pulled without a Store review.
    """
    result = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "sync_extension_actions.py"), "--check"],
        capture_output=True,
        text=True,
        check=False,
    )
    output = (result.stdout + result.stderr).strip()
    for line in output.splitlines():
        print(f"  {line}")
    return 0 if result.returncode == 0 else 1


def check_source_link_hosts() -> int:
    """The extension's citation policy must admit exactly the corpus host.

    `chrome-extension/links.js` validates citations against an exact host set,
    and a citation can only ever arrive from an approved record — which the
    source policy admits from exactly one host, `ritaj.birzeit.edu`. So the two
    sets must be equal, and both directions of inequality are real failures:

      * **wider** than the source policy: a response body claiming a citation on
        some other Birzeit host would be rendered as a clickable link, even
        though no approved record could have produced it. This is what the set
        looked like until 2026-08-25 — four hosts, sized for the withdrawn
        `data/links.yaml` map rather than for the corpus.
      * **narrower**: a legitimate citation is silently dropped, so the answer
        keeps its claim and loses its evidence.

    Deliberately checked against `source_policy.ALLOWED_HOST` rather than
    against `navigation.js`. Those two client policies answer different
    questions and must not be merged — see the header of links.js.
    """
    policy = EXT / "links.js"
    if not policy.exists():
        print("  ERROR chrome-extension/links.js is missing")
        return 1

    block = re.search(r"OFFICIAL_HOSTS\s*=\s*new Set\(\[(.*?)\]\)", policy.read_text(
        encoding="utf-8"), re.S)
    if not block:
        print("  ERROR could not find OFFICIAL_HOSTS in links.js")
        return 1
    allowed = set(re.findall(r"'([^']+)'", block.group(1)))
    expected = {source_policy.ALLOWED_HOST}

    errors = 0
    for host in sorted(allowed - expected):
        print(f"  ERROR links.js admits citations on {host!r}, which the source "
              "policy never lets into the corpus")
        errors += 1
    for host in sorted(expected - allowed):
        print(f"  ERROR links.js rejects {host!r}, the one host approved records "
              "are cited from — citations would be dropped")
        errors += 1
    if not errors:
        print(f"  link hosts OK — citations admitted on exactly "
              f"{sorted(expected)}, matching the source policy")
    return errors


def check_package_completeness() -> int:
    """Everything the extension loads must be in the package, and vice versa.

    The failure this exists for is invisible in the artifact: an allowlist can
    verify that the files it names are present, and has no way to notice a file
    it does not name. `actions.js`, `actions.generated.js`, `links.js` and
    `transport.js` were imported by `sidepanel.js` and absent from every archive
    built for two and a half weeks. The zip was well-formed, reproducible and
    correctly checksummed the whole time.

    So the set is derived from the manifest's entry points by following imports
    (`extension_bundle.resolve`), and `package_extension.DECLARED` is kept as
    the record that a human reviewed the contents. Both directions of
    disagreement fail: a reached-but-undeclared file would ship unreviewed, and
    a declared-but-unreached file is either dead weight or a deleted import.
    """
    try:
        reached = set(resolve(EXT))
    except BundleError as exc:
        print(f"  ERROR {exc}")
        return 1

    declared = set(DECLARED)
    errors = 0
    for name in sorted(reached - declared):
        print(f"  ERROR {name} is loaded by the extension but missing from "
              "package_extension.DECLARED — it would not be in the store package")
        errors += 1
    for name in sorted(declared - reached):
        print(f"  ERROR {name} is packaged but nothing in the extension loads it")
        errors += 1

    # Test files must never reach the package. They import node:test, which does
    # not exist in a browser, and they are not what the store reviewed.
    for name in sorted(reached):
        if name.endswith((".test.mjs", ".test.js", ".spec.js")):
            print(f"  ERROR {name} is a test file and is reachable from the manifest")
            errors += 1

    if not errors:
        print(f"  package OK — {len(reached)} runtime file(s), every import resolved")
    return errors


def check_release_record() -> int:
    """This version must be described, and must not already mean something else.

    Two separate guarantees, and the second is the one that was actually
    breached: `1.2.0` was set once and left alone through five further commits
    to packaged files, so the version string identifies no particular build.
    Comparing the working tree's payload fingerprint against the ledger turns
    that into a build failure at the moment the divergence appears.
    """
    version = json.loads((EXT / "manifest.json").read_text(encoding="utf-8"))["version"]
    errors = 0

    if not CHANGELOG.exists():
        print(f"  ERROR {CHANGELOG.relative_to(ROOT)} is missing")
        return 1
    changelog = CHANGELOG.read_text(encoding="utf-8")
    if not re.search(rf"^##\s+{re.escape(version)}\b", changelog, re.M):
        print(f"  ERROR chrome-extension/CHANGELOG.md has no '## {version}' section — "
              "a version nobody described is a version nobody can identify later")
        errors += 1

    if not LEDGER.exists():
        print(f"  ERROR {LEDGER.relative_to(ROOT)} is missing — there would be no "
              "record of which build reached the store")
        return errors + 1

    try:
        releases = json.loads(LEDGER.read_text(encoding="utf-8")).get("releases", [])
    except ValueError as exc:
        print(f"  ERROR {LEDGER.relative_to(ROOT)} is not valid JSON: {exc}")
        return errors + 1

    recorded = next((r for r in releases if r.get("version") == version), None)
    if recorded:
        current = payload_digest(EXT)
        if recorded.get("payload_sha256") != current:
            print(f"  ERROR v{version} is already recorded in the release ledger with "
                  f"payload {str(recorded.get('payload_sha256'))[:12]}…, but the tree "
                  f"is now {current[:12]}…")
            print("        Two different extensions cannot share one version string — "
                  "that is how 1.2.0 stopped meaning anything. Bump the version and "
                  "add a CHANGELOG section.")
            errors += 1
        else:
            print(f"  release record OK — v{version} matches the ledger "
                  f"({recorded.get('store_status', 'unknown')})")
    else:
        print(f"  release record OK — v{version} is described and not yet released")
    return errors


def main() -> None:
    print("Extension manifest\n")
    errors = check_manifest()
    print("\nNavigation allowlist parity\n")
    errors += check_allowlist_matches_registry()
    print("\nBundled offline registry\n")
    errors += check_bundled_actions_current()
    print("\nSource link host parity\n")
    errors += check_source_link_hosts()
    print("\nRequest limit parity\n")
    errors += check_request_limits_match()
    print("\nStatic hygiene\n")
    errors += check_no_stale_references()
    print("\nPackage completeness\n")
    errors += check_package_completeness()
    print("\nRelease record\n")
    errors += check_release_record()

    print()
    if errors:
        sys.exit(f"FAILED: {errors} problem(s).")
    print("OK — minimal permissions, allowlist matches the registry, package complete.")


if __name__ == "__main__":
    main()
