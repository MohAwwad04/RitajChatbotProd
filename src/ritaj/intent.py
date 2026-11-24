"""Deterministic query intent — for retrieval only, never for the answer.

The two QA rounds failed the same way six times: the same question, asked with
different words, retrieved different evidence and so got a different outcome.

    «كيف اسجل بالجامعة؟»               full answer      (r2-08 ✅)
    «كيف اسجل ببيرزيت؟»                abstention       (r2-07 ❌)
    "How do I apply to Birzeit?"       full answer      (r2-09 ✅)
    "How do I register at Birzeit?"    abstention       (r2-01 ❌)

Both retrievers are literal in their own way. BM25 matches tokens, so
«ببيرزيت» and «بالجامعة» are unrelated strings. The dense retriever is more
forgiving but still ranks by similarity to the words that were typed, and the
cross-encoder only ever reranks what recall produced. Nothing in that pipeline
knows that four phrasings are one question.

So a small, reviewed layer says so. `data/query_intents.yaml` holds a canonical
phrasing per intent, and retrieval searches the student's words AND the
canonical phrasing, fusing the rankings.

## Three rules that keep this from becoming an answer path

  1. **It chooses what is searched for, never what is said.** If the canonical
     query retrieves nothing above the relevance floor, the assistant still
     abstains. The intent layer cannot manufacture evidence.
  2. **It is deterministic and reviewable.** Regex over reviewed phrases, so a
     reviewer can point at the exact pattern that fired. A learned classifier
     would put routing back under a model, which is the authority this design
     withholds.
  3. **Excludes are checked before patterns.** "Register" is admission at the
     university level and course registration at the semester level, and the
     word alone cannot tell them apart. Whichever intent is chosen, the other
     must remain reachable — a layer that collapsed them would trade six wrong
     abstentions for six wrong answers.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

from . import arabic

INTENTS_PATH = Path(__file__).resolve().parents[2] / "data" / "query_intents.yaml"

# An alias may only be applied at a word boundary. Arabic has no case and few
# separators, so a naive substring replace would rewrite the inside of unrelated
# words — «الجداد» inside a longer token, say — and quietly change what was
# searched for.
_WORD_EDGE = r"(?<![\w؀-ۿ])%s(?![\w؀-ۿ])"


@dataclass(frozen=True)
class Intent:
    id: str
    canonical_ar: str
    canonical_en: str
    patterns_ar: tuple[re.Pattern[str], ...] = ()
    patterns_en: tuple[re.Pattern[str], ...] = ()
    excludes_ar: tuple[re.Pattern[str], ...] = ()
    excludes_en: tuple[re.Pattern[str], ...] = ()
    notes: str = ""
    # A navigation action id when this intent asks for one reviewed Ritaj page.
    # It still only decides what is searched for: the page is offered only if
    # retrieval independently ranks that page's own route note first, above the
    # floor (navigation.resolve). Neither signal alone can route.
    route: str = ""

    def canonical(self, language: str) -> str:
        return self.canonical_ar if language == "ar" else self.canonical_en

    def matches(self, normalized: str) -> bool:
        """True when this intent fires and nothing excludes it."""
        for pattern in self.excludes_ar + self.excludes_en:
            if pattern.search(normalized):
                return False
        return any(p.search(normalized) for p in self.patterns_ar + self.patterns_en)


@dataclass(frozen=True)
class Alias:
    """One reviewed query rewrite. `kind` is what makes it readable as evidence.

    `dialect` generalises — «وين» is «أين» for anyone who types it. `observed`
    does not: it is one misspelling seen once in real input, and handling it
    says nothing about the next one. See the header of data/query_intents.yaml.
    """

    source: str
    target: str
    kind: str = "observed"
    seen_in: str = ""
    note: str = ""
    pattern: re.Pattern[str] = field(default=None, repr=False)  # type: ignore[assignment]


def _compile(patterns) -> tuple[re.Pattern[str], ...]:
    out = []
    for raw in patterns or []:
        try:
            out.append(re.compile(str(raw), re.I))
        except re.error:
            # A malformed pattern disables one rule, not retrieval. The build
            # gate (scripts/check_query_intents.py) is where it fails loudly.
            continue
    return tuple(out)


@lru_cache(maxsize=1)
def _load(path: str | None = None) -> tuple[tuple[Intent, ...], tuple[Alias, ...]]:
    target = Path(path) if path else INTENTS_PATH
    if not target.exists():
        return (), ()
    import yaml  # noqa: PLC0415

    try:
        data = yaml.safe_load(target.read_text(encoding="utf-8")) or {}
    except Exception:  # noqa: BLE001 — a broken file disables the layer, not chat
        return (), ()
    if not isinstance(data, dict):
        return (), ()

    intents = []
    for record in data.get("intents") or []:
        if not isinstance(record, dict) or not record.get("id"):
            continue
        intents.append(Intent(
            id=str(record["id"]),
            canonical_ar=str(record.get("canonical_ar") or ""),
            canonical_en=str(record.get("canonical_en") or ""),
            patterns_ar=_compile(record.get("patterns_ar")),
            patterns_en=_compile(record.get("patterns_en")),
            excludes_ar=_compile(record.get("excludes_ar")),
            excludes_en=_compile(record.get("excludes_en")),
            notes=str(record.get("notes") or ""),
            route=str(record.get("route") or ""),
        ))

    aliases = []
    for record in data.get("aliases") or []:
        if not isinstance(record, dict) or not record.get("from"):
            continue
        source = arabic.normalize_light(str(record["from"]))
        aliases.append(Alias(
            source=source,
            target=arabic.normalize_light(str(record.get("to") or "")),
            kind=str(record.get("kind") or "observed"),
            seen_in=str(record.get("seen_in") or ""),
            note=str(record.get("note") or ""),
            pattern=re.compile(_WORD_EDGE % re.escape(source)),
        ))
    # Longest first, so «للجداد» is rewritten before «الجداد» can match part of
    # it and leave a worse string behind.
    aliases.sort(key=lambda a: len(a.source), reverse=True)
    return tuple(intents), tuple(aliases)


def reload_intents() -> None:
    _load.cache_clear()


def intents() -> tuple[Intent, ...]:
    return _load()[0]


def aliases() -> tuple[Alias, ...]:
    return _load()[1]


def apply_aliases(question: str) -> str:
    """Rewrite reviewed dialect forms and observed misspellings in a QUERY.

    Applied to the query only. Source text is never touched: an alias inserted
    into a document would change what the assistant can quote, and a student
    would then be shown words nobody published.
    """
    text = arabic.normalize_light(question or "")
    for alias in aliases():
        if alias.target:
            text = alias.pattern.sub(alias.target, text)
    return text


def classify(question: str) -> Intent | None:
    """The one intent this question is asking for, or None.

    None is a normal and frequent outcome — most questions are not one of the
    handful of intents that were getting split on wording. Ambiguity also
    resolves to None: if two intents fire, routing to either would be a guess,
    and the ordinary retrieval path is the better answer to "I am not sure".
    """
    normalized = apply_aliases(question)
    if not normalized.strip():
        return None
    hits = [intent for intent in intents() if intent.matches(normalized)]
    if len(hits) != 1:
        return None
    return hits[0]


def queries_for(question: str, language: str) -> list[str]:
    """The strings retrieval should search, best-first.

    Always starts with the student's own words (aliases applied), because that
    is what the reranker will judge relevance against. The canonical phrasing is
    appended when an intent is confidently identified, and is what lets
    «كيف اسجل ببيرزيت؟» reach the same page as «كيف اسجل بالجامعة؟».
    """
    primary = apply_aliases(question)
    out = [primary]
    intent = classify(question)
    if intent is not None:
        canonical = intent.canonical(language)
        if canonical and canonical != primary:
            out.append(canonical)
        # Route notes hold Ritaj's English menu labels, so a route intent is
        # also searched in its English phrasing: an Arabic question then has a
        # query the reranker can score against the only note that exists.
        if intent.route and intent.canonical_en and intent.canonical_en not in out:
            out.append(intent.canonical_en)
    return out
