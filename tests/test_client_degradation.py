"""The clients degrade feature by feature — Phase 5.

Two client invariants that the QA rounds broke, held by inspecting the source
that ships. That is a weaker test than driving the UI, and it is stated as such:
it proves the *shape* of the code, not its behaviour at runtime. The behavioural
half lives where a browser exists — `node scripts/e2e_extension.mjs` for the
extension, and the portal's build/lint for type-level guarantees.

It is worth having anyway, because both invariants are one careless edit from
being lost and neither failure is visible in a screenshot:

  * **The page finder must not depend on readiness.** It needs no corpus, no
    model and no quota. Gating it on a single `ready` flag is what made the
    flagship feature die whenever the corpus was unavailable — which is most of
    the time, by design, until a source is approved.
  * **A failed turn must carry nothing from the answer that did not happen.**
    QA case r1-12: the daily-limit message was displayed together with the
    previous answer's content.
"""

from __future__ import annotations

from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
PORTAL = ROOT / "ritaj-student-portal" / "src"


def _read(relative: str) -> str:
    path = PORTAL / relative
    if not path.exists():
        pytest.skip(f"{relative} not present")
    return path.read_text(encoding="utf-8")


def _code(relative: str) -> str:
    """Source with `//` comments stripped.

    These files explain the bugs they fixed, quoting the old code verbatim. A
    check for "this pattern is gone" that reads the comments would fail on the
    explanation of why it is gone — which is a good reason to keep the comment
    and a bad reason to weaken the check.
    """
    lines = []
    for line in _read(relative).splitlines():
        stripped = line.lstrip()
        if stripped.startswith(("//", "*", "/*")):
            continue
        lines.append(line.split("  //")[0])
    return "\n".join(lines)


def test_the_page_finder_is_not_gated_on_readiness():
    """It renders from the destination registry alone, like the extension's."""
    panel = _code("components/dashboard/NavigationPanel.tsx")
    assert "capabilities?.navigation" in panel
    for forbidden in ("capabilities.ready", "capabilities?.ready",
                      "modes.ready", "generation_ready", "retrieval_ready"):
        assert forbidden not in panel, (
            f"NavigationPanel consults {forbidden} — the page finder needs no "
            "corpus, no model and no quota, and must not disappear with them"
        )


def test_the_status_surfaces_read_modes_rather_than_the_legacy_ready_flag():
    """`ready` stayed true with the quota spent and the circuit open."""
    for relative in ("components/layout/StatusPanel.tsx", "components/layout/Header.tsx"):
        source = _code(relative)
        assert "modesOf(" in source, f"{relative} does not read the modes block"
        assert "capabilities?.ready" not in source, (
            f"{relative} still reads the legacy top-level `ready`, which is true "
            "while generation is unavailable"
        )


def test_the_status_panel_reports_each_capability_separately():
    panel = _read("components/layout/StatusPanel.tsx")
    for mode in ("navigation_ready", "retrieval_ready", "generation_ready"):
        assert mode in panel, f"{mode} is not surfaced separately"


def test_message_ids_cannot_collide():
    """`Date.now()` and `Date.now() + 1` collide inside one millisecond.

    The user turn took `Date.now()` and the assistant's `Date.now() + 1`, so the
    NEXT user turn could be handed the id the previous assistant bubble already
    held. React keyed two messages the same, and a patch aimed at one landed on
    the other — which is how a fresh quota error appeared beside the previous
    answer's content.
    """
    data = _read("components/chatbot/chatData.ts")
    assert "nextMessageId" in data
    page = _code("components/chatbot/ChatbotPage.tsx")
    assert "nextMessageId()" in page
    assert "Date.now() + 1" not in page
    assert "id: Date.now()" not in page


def test_a_failed_turn_clears_every_piece_of_answer_state():
    """A refusal must not arrive wearing the evidence of an answer."""
    page = _read("components/chatbot/ChatbotPage.tsx")
    assert "renderFailure" in page
    # The failure bubble is constructed whole, with each attachment explicitly
    # cleared, rather than patched onto whatever was there.
    for field in ("links: undefined", "images: undefined",
                  "sources: undefined", "navigation: undefined"):
        assert field in page, f"renderFailure does not clear {field}"


def test_answer_attachments_are_never_added_to_a_failed_turn():
    page = _read("components/chatbot/ChatbotPage.tsx")
    assert page.count("m.failed ? m :") >= 3, (
        "links, sources and navigation must each refuse to attach to a failed turn"
    )
    thread = _read("components/chatbot/ChatThread.tsx")
    assert thread.count("!message.failed") >= 3, (
        "the thread must not render sources, navigation or links on a failed turn"
    )


def test_the_portal_validates_urls_before_rendering_them():
    """Independent of the server, which is the point of a second check."""
    chat = _read("api/chat.ts")
    assert "validateLinks(event.links)" in chat
    assert "validateAction(event.action)" in chat
    assert "validateSources(event.sources)" in chat


def test_unknown_stream_events_are_ignored_rather_than_breaking_the_turn():
    """Forward compatibility: a later release may add an event type."""
    chat = _read("api/chat.ts")
    switch_body = chat[chat.find("switch (event.type)"):]
    assert "default:" not in switch_body.split("}")[0], (
        "an unknown event must fall through silently, not hit a default that acts"
    )


# --- the two clients must agree about capability state -----------------------
EXTENSION = ROOT / "chrome-extension"


def test_both_clients_derive_readiness_from_the_same_field():
    """The exit gate: portal and extension show the same capability state.

    They render it differently — the portal has three rows, the panel has one
    pill — and that is fine. What is not fine is disagreeing about the STATE,
    which is what happened while the portal read the legacy top-level `ready`
    (true with the quota spent) and the extension read `modes.ready` (false).
    """
    panel = EXTENSION / "sidepanel.js"
    if not panel.exists():
        pytest.skip("extension not present")
    extension = panel.read_text(encoding="utf-8")
    assert "caps.modes ? caps.modes.ready : caps.ready" in extension, (
        "the extension no longer prefers modes.ready"
    )
    portal = _code("api/capabilities.ts")
    assert "if (capabilities.modes) return capabilities.modes" in portal, (
        "the portal no longer prefers the modes block"
    )
    # Both fall back to the legacy flag for a backend that predates `modes`,
    # rather than one of them guessing.
    assert "capabilities.ready" in portal
