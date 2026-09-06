"""The store package contains everything the extension loads.

On 2026-08-20 an archive was built and it was missing `actions.js`,
`actions.generated.js`, `links.js` and `transport.js` — four ES modules
`sidepanel.js` imports. It installed a side panel that failed on its first
`import` statement and rendered nothing.

Nothing caught it, and nothing could have: the packaging list was written by
hand, and an allowlist can only verify that the files it names are present. The
archive was well-formed, reproducible and correctly checksummed the entire time.
Every existing check read `chrome-extension/`, where all eleven files were sitting.

So the file set is derived from the manifest by following imports, and these
tests are what stop it drifting again.
"""

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
EXT = ROOT / "chrome-extension"
sys.path.insert(0, str(ROOT / "scripts"))

from extension_bundle import BundleError, payload_digest, resolve  # noqa: E402
from package_extension import DECLARED  # noqa: E402


def test_every_module_the_extension_imports_is_in_the_package():
    assert sorted(DECLARED) == resolve(EXT), (
        "package_extension.DECLARED and what the manifest actually reaches have "
        "diverged — this is the 2026-08-20 failure"
    )


def test_the_modules_that_were_missing_are_in_the_package():
    """Named explicitly. A regression here has a two-and-a-half-week precedent."""
    reached = set(resolve(EXT))
    for name in ("actions.js", "actions.generated.js", "links.js", "transport.js"):
        assert name in reached, f"{name} is imported by the panel but would not ship"


def test_the_resolver_follows_imports_transitively(tmp_path):
    """`sidepanel.js` imports `actions.js`, which imports `actions.generated.js`.
    A resolver that only looked one level deep would still ship a broken panel."""
    (tmp_path / "manifest.json").write_text(json.dumps({
        "manifest_version": 3,
        "background": {"service_worker": "sw.js", "type": "module"},
        "side_panel": {"default_path": "panel.html"},
    }), encoding="utf-8")
    (tmp_path / "sw.js").write_text("export const a = 1\n", encoding="utf-8")
    (tmp_path / "panel.html").write_text(
        '<link rel="stylesheet" href="panel.css">'
        '<script type="module" src="panel.js"></script>', encoding="utf-8")
    (tmp_path / "panel.css").write_text("body{}", encoding="utf-8")
    (tmp_path / "panel.js").write_text("import { x } from './deep.js'\n", encoding="utf-8")
    (tmp_path / "deep.js").write_text("import './deeper.js'\nexport const x = 1\n",
                                      encoding="utf-8")
    (tmp_path / "deeper.js").write_text("// leaf\n", encoding="utf-8")

    assert resolve(tmp_path) == [
        "deep.js", "deeper.js", "manifest.json", "panel.css", "panel.html",
        "panel.js", "sw.js",
    ]


def test_an_import_of_a_file_that_does_not_exist_is_a_build_failure(tmp_path):
    (tmp_path / "manifest.json").write_text(json.dumps({
        "manifest_version": 3, "side_panel": {"default_path": "panel.html"},
    }), encoding="utf-8")
    (tmp_path / "panel.html").write_text(
        '<script type="module" src="panel.js"></script>', encoding="utf-8")
    (tmp_path / "panel.js").write_text("import './gone.js'\n", encoding="utf-8")

    with pytest.raises(BundleError, match="does not exist"):
        resolve(tmp_path)


def test_remote_and_bare_specifiers_are_handled(tmp_path):
    """A CDN URL is not a package member; a bare specifier needs a bundler this
    extension does not have, so it is an error rather than something to skip."""
    (tmp_path / "manifest.json").write_text(json.dumps({
        "manifest_version": 3, "side_panel": {"default_path": "panel.html"},
    }), encoding="utf-8")
    (tmp_path / "panel.html").write_text(
        '<script src="https://cdn.example/x.js"></script>'
        '<script type="module" src="panel.js"></script>', encoding="utf-8")
    (tmp_path / "panel.js").write_text("import 'lodash'\n", encoding="utf-8")

    with pytest.raises(BundleError, match="bare specifier"):
        resolve(tmp_path)


def test_a_reference_outside_the_extension_is_refused(tmp_path):
    (tmp_path / "manifest.json").write_text(json.dumps({
        "manifest_version": 3, "side_panel": {"default_path": "panel.html"},
    }), encoding="utf-8")
    (tmp_path / "panel.html").write_text(
        '<script type="module" src="panel.js"></script>', encoding="utf-8")
    (tmp_path / "panel.js").write_text("import '../../secrets.js'\n", encoding="utf-8")

    with pytest.raises(BundleError, match="outside the extension"):
        resolve(tmp_path)


def test_no_test_file_is_reachable_from_the_manifest():
    """Unit tests import `node:test`, which does not exist in a browser."""
    assert not [n for n in resolve(EXT) if ".test." in n or ".spec." in n]


# --- the release record ------------------------------------------------------

def test_the_manifest_version_has_a_changelog_section():
    version = json.loads((EXT / "manifest.json").read_text(encoding="utf-8"))["version"]
    changelog = (EXT / "CHANGELOG.md").read_text(encoding="utf-8")
    assert f"## {version}" in changelog, (
        f"v{version} is not described in chrome-extension/CHANGELOG.md — a version "
        "nobody wrote down is a version nobody can identify in the store later"
    )


def test_no_released_version_is_reused_for_different_contents():
    """`1.2.0` covered five different extension trees, which is why "what is in
    the store?" had no answer. One version string, one payload."""
    ledger = json.loads(
        (ROOT / "release" / "extension-releases.json").read_text(encoding="utf-8"))
    version = json.loads((EXT / "manifest.json").read_text(encoding="utf-8"))["version"]
    recorded = next((r for r in ledger["releases"] if r["version"] == version), None)
    if recorded is None:
        pytest.skip(f"v{version} has not been released yet")
    assert recorded["payload_sha256"] == payload_digest(EXT)


def test_the_payload_digest_tracks_contents_and_not_the_archive():
    """It must change when a shipped file changes, and not when packaging does."""
    before = payload_digest(EXT)
    assert before == payload_digest(EXT)                       # stable
    assert before == payload_digest(EXT, resolve(EXT))         # order-independent
    assert payload_digest(EXT, ["manifest.json"]) != before    # contents-sensitive
