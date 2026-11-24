"""Model-free follow-ups for the navigation assistant.

Measured 24 Nov 2026 on the live Space: the clients send the last turns with
every message, but navigation-only mode resolved each message on its own, so
0 of 7 follow-ups ("open it", "افتحها", "and the final exams?") reached the
right page, and sending the history changed nothing in 7 of 7.

Rewriting a follow-up with the in-container 0.6B model would be slow on a
shared CPU and would put the destination back under a model's influence. This
uses the conversation only to recover WHICH REVIEWED PAGE the previous answer
named, and nothing here can produce a destination that is not in the reviewed
registry:

  referential   "open it", "افتحها", "take me there" — the whole message, from
                the fixed phrase lists below — reuses the previous answer's
                page. After a generic Site Map fallback there is no page to
                reuse, and the caller keeps the fallback instead of guessing.
  language      "بالعربي", "in English" repeats the previous page's directions
                in the requested language.

Not handled, deliberately: elliptical follow-ups ("and the final exams?"). Tried
and measured on 24 Nov 2026 — letting them reach retrieval moved no case from
Site Map to the right page, because retrieval rejects those topics even as full
standalone questions ("how do I drop a course" → Site Map). That was the general
routing-coverage gap, fixed separately (docs/ROUTING_CALIBRATION.md), and widening what reaches retrieval
without fixing it only adds risk.

The previous page is recognised by its own reviewed directions text appearing
in the last assistant turn — an exact string, so a student-edited or forged
history can at most name another REVIEWED page, which is what typing its name
would do anyway.
"""

from __future__ import annotations

from . import navigation

# Whole-message phrases, compared after navigation._normalize. Kept short and
# unambiguous: each one only makes sense as "the page you just named".
_REFERENTIAL = {
    # English
    "open it", "open that", "open this", "open the page", "open that page",
    "open this page", "open the link", "take me there", "take me to it",
    "go there", "go to it", "show it", "show it to me", "that one", "this one",
    "yes open it", "ok open it", "okay open it", "please open it", "open it please",
    # Arabic (normalized forms: ة→ه, أ/إ/آ→ا, ى→ي are applied by _normalize)
    "افتحها", "افتحه", "افتحيها", "افتحلي اياها", "افتحها لي", "افتحه لي",
    "افتح الصفحه", "افتحلي الصفحه", "خذني اليها", "خذني لها", "خذني هناك",
    "وديني عليها", "وديني اياها", "وديني هناك", "هاي", "هاي الصفحه", "هاد",
    "اه افتحها", "نعم افتحها", "تمام افتحها", "يلا افتحها",
}
_TO_ARABIC = {"بالعربي", "بالعربيه", "بالعربي لو سمحت", "بالعربيه لو سمحت",
              "بالعربي من فضلك", "in arabic", "in arabic please", "arabic please"}
_TO_ENGLISH = {"in english", "in english please", "english please", "بالانجليزي",
               "بالانجليزيه", "بالانجليزي لو سمحت", "بالانجليزيه لو سمحت"}


def _normalize(text: str) -> str:
    return navigation._normalize(text)


def previous_route(history: list[dict]) -> navigation.Action | None:
    """The reviewed page named by the LAST assistant turn, or None.

    Only the last assistant turn counts: an older page is not what "open it"
    refers to once something else has been said since.
    """
    last = next((t for t in reversed(history or []) if t.get("role") == "assistant"), None)
    if not last or not last.get("content"):
        return None
    content = last["content"]
    best: tuple[int, navigation.Action] | None = None
    for action in navigation.load_registry().values():
        if not action.enabled or not (action.path_en or action.path_ar):
            continue  # an action with no click path has generic directions
        for locale in ("en", "ar"):
            directions = action.directions(locale)
            # Longest match wins, so a path that is a prefix of a longer one
            # ("Site Map > Student Menu") never shadows the page it leads to.
            if directions in content and (best is None or len(directions) > best[0]):
                best = (len(directions), action)
    return best[1] if best else None


def requested_locale(message: str) -> str | None:
    """'ar' / 'en' when the whole message asks for the previous answer in a language."""
    text = _normalize(message)
    if text in _TO_ARABIC:
        return "ar"
    if text in _TO_ENGLISH:
        return "en"
    return None


def is_referential(message: str) -> bool:
    return _normalize(message) in _REFERENTIAL or requested_locale(message) is not None
