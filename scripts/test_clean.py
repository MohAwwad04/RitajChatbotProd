#!/usr/bin/env python3
"""Run the model-free suite against an empty release corpus, not local drafts.

The local collaborator profile deliberately publishes an unverified Qdrant
corpus and uses aggregate logs. Tests that assert the release state need a
separate process because config/corpus paths are read at import time.
"""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def main() -> int:
    with tempfile.TemporaryDirectory(prefix="ritaj-clean-tests-") as corpus_root:
        env = dict(os.environ)
        env.update({
            "CORPUS_ROOT": corpus_root,
            "REQUIRE_VERIFIED_CORPUS": "1",
            "CHAT_LOG_MODE": "aggregate",
            "ENVIRONMENT": "development",
            "NAVIGATION_ONLY": "0",  # legacy answer-path regression suite
        })
        return subprocess.call([sys.executable, "-m", "pytest", "-q", *sys.argv[1:]],
                               cwd=ROOT, env=env)


if __name__ == "__main__":
    raise SystemExit(main())
