"""Corpus artifact identity — which knowledge build is answering questions.

Phase 2 makes the index an *immutable, versioned artifact* rather than something
rebuilt from whatever happens to be in `data/raw/` at boot. That only means
anything if the running service can name the version it loaded, so:

  * `scripts/build_index.py` writes `data/corpus/<version>/manifest.json` and
    points `data/corpus/CURRENT` at it;
  * this module reads that pointer;
  * `/ready`, the release manifest and the admin console all report it.

Everything here is best-effort and read-only: a missing or malformed artifact
yields None rather than raising, because the corpus version is diagnostic
metadata, not something answering should depend on.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

# data/corpus/ at the repo root, resolved independently of the cwd
# (src/ritaj/corpus.py -> parents[2] is the repo root), like links.py does.
#
# Local collaborators can point this at `.local/corpus` so publishing an
# explicitly-unverified development artifact never edits the tracked
# data/corpus/CURRENT withdrawal record.  Production leaves it unset and keeps
# the release-controlled path below.
_PROJECT_ROOT = Path(__file__).resolve().parents[2]
_configured_root = os.getenv("CORPUS_ROOT", "").strip()
CORPUS_ROOT = (
    Path(_configured_root).expanduser()
    if _configured_root
    else _PROJECT_ROOT / "data" / "corpus"
)
if not CORPUS_ROOT.is_absolute():
    CORPUS_ROOT = _PROJECT_ROOT / CORPUS_ROOT
CORPUS_ROOT = CORPUS_ROOT.resolve()
CURRENT_POINTER = CORPUS_ROOT / "CURRENT"
# The version CURRENT pointed at before it was withdrawn. Rollback is "copy this
# value back into CURRENT", which is a thing a person can do under pressure at
# 2am; "remember what it used to be" is not.
PREVIOUS_POINTER = CORPUS_ROOT / "PREVIOUS"


def _read_pointer(path: Path) -> str | None:
    """First non-comment, non-blank line of a pointer file, or None.

    Comments are supported because a withdrawn pointer has to be able to say
    *why* it is empty. A bare empty file is indistinguishable from a truncated
    one, and the next person to read it has no way to tell whether the corpus
    was withdrawn deliberately or lost.
    """
    try:
        raw = path.read_text(encoding="utf-8")
    except OSError:
        return None
    for line in raw.splitlines():
        text = line.strip()
        if text and not text.startswith("#"):
            return text
    return None


def current_version() -> str | None:
    """The corpus version this deployment should serve, or None if unbuilt."""
    return _read_pointer(CURRENT_POINTER)


def previous_version() -> str | None:
    """The version to roll back to, or None if there is nothing to roll back to."""
    return _read_pointer(PREVIOUS_POINTER)


def artifact_dir(version: str | None = None) -> Path | None:
    """Directory holding the given (default: current) corpus artifact."""
    version = version or current_version()
    if not version:
        return None
    path = CORPUS_ROOT / version
    return path if path.is_dir() else None


def manifest(version: str | None = None) -> dict | None:
    """The corpus build manifest: chunk counts, checksums, source ids, dates."""
    directory = artifact_dir(version)
    if directory is None:
        return None
    try:
        return json.loads((directory / "manifest.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def summary() -> dict:
    """Small, safe-to-expose description of the loaded corpus.

    Shown by /ready and the release manifest. Deliberately omits file paths and
    raw source text — it is a public health surface.
    """
    version = current_version()
    man = manifest(version) or {}
    return {
        "version": version,
        "built_at": man.get("built_at"),
        "documents": man.get("documents"),
        "chunks": man.get("chunks"),
        "sources_sha256": man.get("sources_sha256"),
        # Whether every indexed source passed the Ritaj-only source policy.
        # False means the operator deliberately published material that did not
        # — off-domain, unverified acquisition, or carrying SAMPLE placeholder
        # text. That is a decision an operator is allowed to make, and it is not
        # a decision a student should have to discover from a wrong answer, so
        # it travels with the corpus and both clients surface it.
        #
        # Absent in an older manifest, which predates any unverified publish, so
        # the safe reading of a missing value is True.
        "verified": bool(man.get("verified", True)),
        "provenance_note": man.get("provenance_note") or "",
        # Why this artifact may not be answered from, or None when it may be.
        # Reported next to the version so a student-facing client can say
        # "factual answers are off" and an operator can see which artifact was
        # refused, rather than the version simply vanishing from /ready.
        "serving_problem": serving_problem(version),
        "rollback_to": previous_version(),
    }


def serving_problem(version: str | None = None) -> str | None:
    """Why the given (default: current) artifact must not answer questions.

    The unverified corpus published on 2026-08-20 is why this exists. It was a
    deliberate operator decision — publish the quarantined development corpus so
    the assistant says *something* while an authorized Ritaj acquisition path is
    pursued — and it worked exactly as feared: the two-round QA pass got
    confident answers about faculty counts and tuition rates out of documents
    whose sources are off-domain and partly placeholder text.

    "Do not serve unverified material" is a policy, so it lives in code. Moving
    the CURRENT pointer alone would leave the next person one one-line edit away
    from re-publishing it without noticing what they had done.

    Returns None when the artifact may be served.
    """
    from .config import settings  # noqa: PLC0415 — avoids an import cycle at load

    version = version or current_version()
    if not version:
        return "no corpus version is published"
    man = manifest(version)
    if man is None:
        return f"artifact {version} has no readable manifest"
    if settings.require_verified_corpus and not bool(man.get("verified", True)):
        note = " ".join(str(man.get("provenance_note") or "").split())
        return (
            f"artifact {version} is marked unverified and REQUIRE_VERIFIED_CORPUS "
            f"is on — it will not be served" + (f" ({note})" if note else "")
        )
    return None
