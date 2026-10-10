#!/usr/bin/env python3
"""Build the Chrome Web Store package — deterministically, from a clean tree.

The documented procedure was a `zip -r` one-liner in a markdown file. Three
problems with that: it zips whatever is in the working tree (including
uncommitted experiments), it produces a different archive every run because zip
records mtimes, and the exclusion list lived only in prose so it drifted.

This produces a **byte-identical archive for a given commit**: entries sorted,
timestamps fixed, permissions normalised. That is what makes the checksum in
`release/manifest.json` mean anything — two people building the same tag can
compare hashes instead of trusting each other.

## Why the file list is computed and not written down

It used to be written down: an allowlist of seven filenames, chosen so that a
test file or a store draft added later would be excluded by default rather than
shipped because nobody updated an ignore pattern. That reasoning is still right,
and the list still failed — in the other direction.

`actions.js`, `actions.generated.js`, `links.js` and `transport.js` were added
to the extension after the list was written. `sidepanel.js` imports all four.
The packager never noticed, because an allowlist can only check that the files
it names exist; it has no way to know about a file it does not name. Every build
after that point produced a valid, reproducible, correctly checksummed archive
containing a side panel that fails on its first `import` — which is not visible
in the zip, in the hash, or in any check that read the source directory instead
of the artifact.

So `extension_bundle.resolve()` computes the set from the manifest's entry
points by following every static reference, and `DECLARED` below is kept as the
review gate the original list was there to be: the two must agree exactly.
Adding a module is still a deliberate, reviewed line in this file — but leaving
one out is now a build failure instead of a broken release.

Usage:
    python scripts/package_extension.py             # refuses a dirty tree
    python scripts/package_extension.py --allow-dirty   # local testing only
    python scripts/package_extension.py --verify    # rebuild and compare hashes
    python scripts/package_extension.py --list      # print the resolved file set
"""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from extension_bundle import BundleError, resolve  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
EXT = ROOT / "chrome-extension"
OUTPUT = ROOT / "ritaj-assistant-extension.zip"

# The reviewed contents of the package, as relative paths. This is checked
# against what the manifest actually reaches (see the module docstring); it is
# not the source of truth for what gets packaged, it is the record that someone
# looked at the change. Sorted, because the comparison is on sets and a stable
# order makes the diff readable.
DECLARED = [
    "actions.generated.js",
    "actions.js",
    "config.js",
    "icons/icon128.png",
    "icons/icon16.png",
    "icons/icon32.png",
    "icons/icon48.png",
    "language.js",
    "links.js",
    "manifest.json",
    "navigation.js",
    "service-worker.js",
    "sidepanel.css",
    "sidepanel.html",
    "sidepanel.js",
    "transport.js",
]

# A fixed timestamp so the archive is reproducible. 1980-01-01 is the earliest
# value the zip format can represent.
FIXED_TIMESTAMP = (1980, 1, 1, 0, 0, 0)


def tree_is_dirty() -> str:
    try:
        return subprocess.run(["git", "status", "--porcelain"], cwd=ROOT,
                              capture_output=True, text=True, check=True).stdout.strip()
    except (subprocess.CalledProcessError, FileNotFoundError):
        return ""


def collect() -> list[str]:
    """The package contents: computed from the manifest, checked against DECLARED.

    Both directions of disagreement are failures, and they are different bugs:

      * **reached but not declared** — a module was added and imported, and
        would ship without anyone having reviewed it as part of the package.
        (Under the old hand-written list this direction silently *dropped* the
        file instead, which is the failure this whole mechanism exists for.)
      * **declared but not reached** — a file is being shipped that nothing
        loads. Usually a leftover from a refactor; occasionally a module whose
        import was deleted by accident, which is worth seeing.
    """
    reached = set(resolve(EXT))
    declared = set(DECLARED)

    problems = []
    for name in sorted(reached - declared):
        problems.append(
            f"  {name} is loaded by the extension but is not in DECLARED — add it "
            "to scripts/package_extension.py")
    for name in sorted(declared - reached):
        problems.append(
            f"  {name} is in DECLARED but nothing in the extension loads it — "
            "remove it, or restore the import that was dropped")
    if problems:
        sys.exit("Package contents disagree with the manifest:\n" + "\n".join(problems))

    return sorted(reached)


def build(destination: Path) -> str:
    names = collect()
    with zipfile.ZipFile(destination, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for name in names:
            info = zipfile.ZipInfo(name, date_time=FIXED_TIMESTAMP)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16  # normalise permissions
            archive.writestr(info, (EXT / name).read_bytes())
    return hashlib.sha256(destination.read_bytes()).hexdigest()


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--allow-dirty", action="store_true",
                    help="package an uncommitted tree (local testing only)")
    ap.add_argument("--verify", action="store_true",
                    help="build twice and confirm the archives are identical")
    ap.add_argument("--list", action="store_true",
                    help="print the resolved package contents and exit")
    ap.add_argument("-o", "--output", type=Path, default=OUTPUT)
    args = ap.parse_args()

    try:
        names = collect()
    except BundleError as exc:
        sys.exit(f"Cannot resolve the extension's file set: {exc}")

    if args.list:
        print("\n".join(names))
        return

    dirty = tree_is_dirty()
    if dirty and not args.allow_dirty:
        sys.exit(
            "Refusing to package a dirty working tree — the archive would not "
            f"correspond to any commit.\n\n{dirty}\n\n"
            "Commit and tag the release, or pass --allow-dirty for local testing."
        )
    if dirty:
        print("WARNING: packaging a DIRTY tree — not reproducible, do not submit.")

    version = json.loads((EXT / "manifest.json").read_text(encoding="utf-8"))["version"]
    digest = build(args.output)

    if args.verify:
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            second = build(Path(tmp) / "again.zip")
        if second != digest:
            sys.exit(f"NOT reproducible: {digest} != {second}")
        print("reproducible: two builds produced identical archives")

    size_kb = args.output.stat().st_size / 1024
    print(f"Built {args.output.name}  v{version}  {size_kb:.1f} KB  {len(names)} files")
    print(f"sha256  {digest}")
    print("\nRecord this checksum in release/manifest.json:")
    print("  python scripts/release_manifest.py -o release/manifest.json")


if __name__ == "__main__":
    main()
