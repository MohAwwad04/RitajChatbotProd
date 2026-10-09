#!/usr/bin/env python3
"""What the extension actually needs at runtime, derived from the manifest.

This exists because the packaging allowlist rotted, silently, in the one
direction that cannot be noticed by looking at the build output.

`package_extension.py` shipped a hand-written list of seven files. Four more
were added to the extension after that list was written — `actions.js`,
`actions.generated.js`, `links.js`, `transport.js` — and `sidepanel.js` imports
all four as ES modules. The packager kept succeeding: an allowlist has no way to
know that something is missing, only that everything it names is present. The
archive it produced was well-formed, correctly checksummed, reproducible, and
loaded a side panel that died on its first `import` statement.

So the file set is **computed** here instead of declared: start at the entry
points the manifest names, follow every static reference, and stop. A module
that nothing imports is not in the bundle; a module that something imports
cannot be left out of it.

Two entry kinds are followed:

  * **HTML** — `src=` and `href=` on local (non-`http(s):`, non-`data:`) paths,
    which covers the stylesheet, the classic `config.js` script, the module
    entry point, and the icon in the header.
  * **JavaScript** — relative `import`/`export … from` specifiers, plus dynamic
    `import()` with a literal argument. Bare specifiers are not resolvable in an
    extension without a bundler and there is no build step here, so one is a
    hard error rather than something to skip.

Icons are added from the manifest's own `icons` / `action.default_icon` maps.

The result is the packaging list AND the check: `check_extension.py` compares it
against the declared allowlist so that adding a module without adding it to the
package fails CI, instead of failing in a student's browser.
"""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

# `import x from './y.js'`, `export { a } from './y.js'`, `import './y.js'`,
# and `import('./y.js')`. Only the specifier is captured.
_STATIC_IMPORT = re.compile(
    r"""(?:^|\s|;)                       # not part of a longer identifier
        (?:import|export)\s*             # the keyword
        (?:[\w*{}\s,$]+?\s*from\s*)?     # optional binding clause
        ['"]([^'"]+)['"]                 # the specifier
    """,
    re.M | re.X,
)
_DYNAMIC_IMPORT = re.compile(r"\bimport\s*\(\s*['\"]([^'\"]+)['\"]\s*\)")
# src="…" / href="…" in HTML, single or double quoted.
_HTML_REF = re.compile(r"""(?:src|href)\s*=\s*['"]([^'"]+)['"]""", re.I)

# References that leave the package: remote URLs (blocked by MV3's CSP anyway
# and separately caught by check_extension.check_no_stale_references), inline
# data, and in-page anchors.
_EXTERNAL = re.compile(r"^(?:[a-z][a-z0-9+.-]*:|//|#)", re.I)


class BundleError(Exception):
    """A reference that cannot be resolved to a file inside the extension."""


def _normalize(base: Path, spec: str, root: Path) -> Path:
    """Resolve one reference relative to the file that made it.

    Query strings and fragments are stripped — `sidepanel.css?v=2` is the same
    file — and the result must stay inside the extension directory, so a
    `../../etc/passwd` in a source file is refused rather than packaged.
    """
    spec = spec.split("?", 1)[0].split("#", 1)[0]
    target = (root / spec.lstrip("/")) if spec.startswith("/") else (base.parent / spec)
    target = target.resolve()
    try:
        target.relative_to(root.resolve())
    except ValueError as exc:
        raise BundleError(
            f"{base.name} references {spec!r}, which resolves outside the extension"
        ) from exc
    return target


def _references(path: Path, root: Path) -> list[Path]:
    """Every local file `path` refers to, in the order they appear."""
    text = path.read_text(encoding="utf-8", errors="ignore")
    out: list[Path] = []

    if path.suffix.lower() in {".html", ".htm"}:
        specs = _HTML_REF.findall(text)
    elif path.suffix.lower() in {".js", ".mjs"}:
        specs = _STATIC_IMPORT.findall(text) + _DYNAMIC_IMPORT.findall(text)
    else:
        return out  # CSS/JSON/PNG carry no references this bundle needs to follow

    for spec in specs:
        if _EXTERNAL.match(spec):
            continue
        if path.suffix.lower() in {".js", ".mjs"} and not spec.startswith((".", "/")):
            # A bare specifier ('lodash') needs a bundler. There is no build
            # step, so this would be a runtime failure in Chrome — surface it
            # here, where it is one line to read, not there.
            raise BundleError(
                f"{path.name} imports the bare specifier {spec!r}; the extension "
                "has no build step, so imports must be relative paths"
            )
        out.append(_normalize(path, spec, root))
    return out


def entry_points(root: Path) -> list[Path]:
    """The files Chrome loads without anything having imported them.

    Read from the manifest rather than listed here, so a manifest change (a new
    options page, a second panel) is picked up by the packager automatically.
    """
    manifest_path = root / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    entries: list[Path] = [manifest_path]

    worker = manifest.get("background", {}).get("service_worker")
    if worker:
        entries.append(root / worker)

    panel = manifest.get("side_panel", {}).get("default_path")
    if panel:
        entries.append(root / panel)
    popup = manifest.get("action", {}).get("default_popup")
    if popup:
        entries.append(root / popup)

    # Other MV3 surfaces, present or not — listed so adding one to the manifest
    # does not need this file changed too.
    for key in ("options_page", "devtools_page", "chrome_url_overrides"):
        value = manifest.get(key)
        if isinstance(value, str):
            entries.append(root / value)
        elif isinstance(value, dict):
            entries.extend(root / v for v in value.values() if isinstance(v, str))

    for icons in (manifest.get("icons"), manifest.get("action", {}).get("default_icon")):
        if isinstance(icons, dict):
            entries.extend(root / v for v in icons.values())
        elif isinstance(icons, str):
            entries.append(root / icons)

    for rule in manifest.get("web_accessible_resources", []) or []:
        for resource in rule.get("resources", []) if isinstance(rule, dict) else []:
            if "*" not in resource:
                entries.append(root / resource)

    return entries


def resolve(root: Path) -> list[str]:
    """Every runtime file, as paths relative to the extension directory, sorted.

    Breadth-first from the entry points, following references transitively. A
    cycle (two modules importing each other) terminates because `seen` is
    checked before a file is walked, not after.
    """
    root = root.resolve()
    queue = entry_points(root)
    seen: set[Path] = set()

    while queue:
        current = queue.pop(0).resolve()
        if current in seen:
            continue
        if not current.is_file():
            raise BundleError(
                f"the extension refers to {current.relative_to(root)}, which does not exist"
            )
        seen.add(current)
        queue.extend(_references(current, root))

    return sorted(p.relative_to(root).as_posix() for p in seen)


def payload_digest(root: Path, names: list[str] | None = None) -> str:
    """A stable fingerprint of the extension's runtime contents.

    Deliberately not the zip's checksum. That one answers "is this the same
    archive?" and changes with compression settings or a packaging-script edit;
    this one answers "is this the same extension?", which is what the release
    ledger has to compare. Computed over `name\0sha256` lines in sorted order,
    so it depends on the file set and its bytes and on nothing else.
    """
    root = root.resolve()
    names = names if names is not None else resolve(root)
    lines = []
    for name in sorted(names):
        digest = hashlib.sha256((root / name).read_bytes()).hexdigest()
        lines.append(f"{name}\0{digest}")
    return hashlib.sha256("\n".join(lines).encode("utf-8")).hexdigest()


if __name__ == "__main__":  # `python scripts/extension_bundle.py` lists the set
    for name in resolve(Path(__file__).resolve().parents[1] / "chrome-extension"):
        print(name)
