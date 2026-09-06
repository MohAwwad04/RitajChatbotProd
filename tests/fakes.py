"""Stand-ins for the provider connection, shared by every suite that stubs it.

`llm` keeps ONE `httpx.Client` for the process (`llm._http()`), so provider
calls reuse a kept-alive connection instead of paying a DNS lookup and a full
TLS handshake on every call — which they did, on every call, including the
follow-up condense call, all of it in front of the first token a student sees.

Before that it called `httpx.post` / `httpx.stream`, the module-level
conveniences that build and discard a client per request, and the suites stubbed
those. The fakes they pass are unchanged and so is every assertion; they are
handed to the client now instead of to the httpx module.
"""

from __future__ import annotations

from ritaj import llm


class FakeClient:
    """Enough of `httpx.Client` for the two methods `llm` calls."""

    def __init__(self, post=None, stream=None):
        self._post = post
        self._stream = stream

    def post(self, url, **kw):
        if self._post is None:
            raise AssertionError("llm made a non-streaming call this test did not stub")
        return self._post(url, **kw)

    def stream(self, method, url, **kw):
        if self._stream is None:
            raise AssertionError("llm opened a stream this test did not stub")
        return self._stream(method, url, **kw)


def patch_client(monkeypatch, *, post=None, stream=None) -> None:
    """Route `llm`'s provider calls to `post` / `stream` for this test."""
    monkeypatch.setattr(llm, "_http", lambda: FakeClient(post, stream))
