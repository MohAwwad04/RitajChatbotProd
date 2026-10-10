"""Test-suite defaults, applied before anything imports `ritaj`.

`ritaj.config.Settings` reads the environment at class-definition time, so these
must be set before the first `from ritaj...` import anywhere in the suite —
which is exactly what a top-level conftest guarantees.

The suite is model-free by design (that is what makes it a CI gate rather than a
nightly job), so:

  * STARTUP_INIT=0 — creating the app must not kick off background
    initialization, which would load a ~2 GB embedder and build an index.
  * ENVIRONMENT=development — production is fail-closed on admin auth and CORS;
    individual tests opt into production explicitly to assert that behaviour.
"""

import os
import tempfile

# A developer's .env configures the running app, not the model-free test suite.
# In particular, NAVIGATION_ONLY and the local unverified corpus change test
# expectations if python-dotenv reads .env during import.
os.environ.setdefault("PYTHON_DOTENV_DISABLED", "1")
os.environ.setdefault("STARTUP_INIT", "0")
os.environ.setdefault("ENVIRONMENT", "development")
os.environ.setdefault("LLM_DAILY_NEURON_BUDGET", "0")  # budget guard off unless a test sets it
os.environ.setdefault("LLM_DAILY_CALL_CAP", "0")
os.environ.setdefault("QDRANT_MODE", "embedded")
_TEST_QDRANT = tempfile.TemporaryDirectory(prefix="ritaj-pytest-qdrant-")
os.environ.setdefault("QDRANT_PATH", _TEST_QDRANT.name)

# The suite must not write to — or delete from — the developer's real chat log.
#
# `chatlog._PATH` is resolved at import from `settings.chat_log_path`, which
# defaults to `chat_log.jsonl` in the repo root. Any test that exercises a chat
# route therefore appended to the real file, which was merely untidy until
# retention started being enforced on append: the next run then rewrote that
# file and dropped everything past CHAT_LOG_RETENTION_DAYS. That is correct
# behaviour pointed at the wrong file, and it cost 2,125 local telemetry rows
# on 2026-08-25 before this line existed.
os.environ.setdefault(
    "CHAT_LOG_PATH",
    os.path.join(tempfile.gettempdir(), "ritaj-test-chat-log.jsonl"),
)

import pytest  # noqa: E402


@pytest.fixture
def reset_readiness():
    """Give a test a clean lifecycle state and restore it afterwards."""
    from ritaj import readiness

    readiness.reset_for_tests()
    yield readiness
    readiness.reset_for_tests()


def pytest_sessionfinish(session, exitstatus):  # noqa: ARG001
    """Close process-wide clients before native worker threads are torn down.

    qdrant-client can leave a transport worker alive after the final test.  On
    Python 3.11 in GitHub Actions that aborted the interpreter after all 602
    tests had passed, turning a green suite into exit 134.
    """
    from ritaj import llm, vectorstore

    vectorstore.close()
    llm.reset_client()
    _TEST_QDRANT.cleanup()
