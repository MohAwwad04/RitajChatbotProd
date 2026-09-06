"""Per-request stage timings — where an answer's seconds actually go.

Answers were taking 20–30 s against a 12 s target and nothing in the system
could say which stage was responsible. What existed:

  * `/chat` recorded `latency_ms`, but its stopwatch started **after**
    `condense` and `retrieve` had already run, so every millisecond spent
    embedding, searching and reranking was outside the number.
  * `/chat/stream` — the route the extension actually uses — recorded no
    latency at all. Of 888 logged interactions, 7 carried a timing.

So the first fix is not a faster stage, it is a number per stage. A `Profile` is
created once per request, passed to the few functions that own a stage, and
lands in the chat log next to the verdict. Then "it feels slow" becomes
"rerank is 9 s of the 24".

Deliberately explicit rather than a `ContextVar`. Sync FastAPI routes run in a
worker thread and a streaming response's generator is resumed through
`anyio.to_thread.run_sync`, which copies the context per call — a context
variable set inside the generator does not survive to the next `__next__`. An
object passed down does.

Cheap by construction: `time.monotonic()` twice per span and a dict write. Never
raises — a profiler that can fail a request is worse than no profiler, so
`span()` records the elapsed time even when the body raises, and re-raises.
"""

from __future__ import annotations

import time
from contextlib import contextmanager


class Profile:
    """Elapsed milliseconds per named stage, in the order they first ran.

    Repeated spans of the same name accumulate (two `grounding` passes are one
    `grounding` total with `grounding_n: 2`), because what a reader wants is
    "how much of the answer was grounding", not a list of individual calls.
    """

    __slots__ = ("_stages", "_counts", "_started")

    def __init__(self) -> None:
        self._stages: dict[str, float] = {}
        self._counts: dict[str, int] = {}
        self._started = time.monotonic()

    @contextmanager
    def span(self, name: str):
        start = time.monotonic()
        try:
            yield
        finally:
            elapsed = (time.monotonic() - start) * 1000
            self._stages[name] = self._stages.get(name, 0.0) + elapsed
            self._counts[name] = self._counts.get(name, 0) + 1

    def mark(self, name: str) -> None:
        """Record a point in time as milliseconds since the request started.

        For things that are not a span with an end — `first_token` being the one
        that matters, since time-to-first-token is what a student actually
        experiences on a streamed answer.
        """
        self._stages.setdefault(name, (time.monotonic() - self._started) * 1000)

    @property
    def total_ms(self) -> float:
        return (time.monotonic() - self._started) * 1000

    def snapshot(self) -> dict:
        """The timings so far, rounded, plus a total. Safe to call repeatedly."""
        out = {name: round(ms, 1) for name, ms in self._stages.items()}
        for name, count in self._counts.items():
            if count > 1:
                out[f"{name}_n"] = count
        out["total"] = round(self.total_ms, 1)
        return out


class _NullProfile(Profile):
    """A profile that measures nothing, for callers that did not ask for one.

    Every instrumented function takes `profile: Profile | None = None` and falls
    back to this, so the instrumentation is invisible to tests, scripts and the
    evaluation harness — and adding a span to a function never obliges its
    callers to change.
    """

    __slots__ = ()

    @contextmanager
    def span(self, name: str):  # noqa: ARG002 — name is part of the interface
        yield

    def mark(self, name: str) -> None:
        pass

    def snapshot(self) -> dict:
        return {}


NULL = _NullProfile()


def of(profile: "Profile | None") -> Profile:
    """`profile` if there is one, otherwise the no-op — one call at the top of
    each instrumented function, so the rest of the body needs no `if`."""
    return profile if profile is not None else NULL
