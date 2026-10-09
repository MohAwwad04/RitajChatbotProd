"""Specific questions need specific evidence — the numbers gate.

`grounding.check` asks whether each sentence is supported by *some* source.
`answer_checks.run` reports coverage, staleness and date consistency. Both can
pass on an answer that is still wrong in the way QA case r1-04 was wrong:

    «كم قسط هندسة الحاسوب؟»  →  "most programs are 125 JD per credit hour"

Every word of that is supported. It answers a different question. The student
asked what Computer Engineering costs; they were given a university-wide rate,
with no program named, no total, and no statement of what kind of figure it is.
One arithmetic step from there — rate × plan hours — produces a confident total
that exists in no source at all, and reads exactly like a fact.

So this module enforces three rules on the finished answer:

  1. **Every number in a claim must exist in a cited source.** Not "be
     derivable from", not "follow from" — appear. This is what makes the
     multiplication above impossible: a computed total is in no snapshot, so it
     cannot be emitted. It is also what stops a hallucinated deadline, gate
     count or phone number.
  2. **Facts must be about the same thing.** A fee and a plan total may only be
     combined when their sources agree on `program_id` and on the period they
     apply to. Two records describing different programs, or different intake
     years, are two facts, and presenting them as one is the r1-04 failure with
     extra steps.
  3. **A conflict abstains, and says what is missing.** When two cited sources
     give different totals for the same program and period, one of them is
     wrong and nothing here can tell which. Picking is guessing; a targeted
     clarification is the honest answer.

Unlike `answer_checks`, this WITHHOLDS. That asymmetry is deliberate: coverage
and staleness are qualities of an answer, while an unsupported number is a
fabricated fact, and there is no version of showing it that is better than not.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date

from . import arabic, source_policy
from .answer_checks import cited_indices

# Numbers, after Arabic-Indic digits have been folded to ASCII. Thousands
# separators are stripped before comparison so "1,250" and "1250" are one value.
_NUMBER = re.compile(r"\d[\d,]*(?:\.\d+)?")
_SEPARATORS = re.compile(r"[,،]")

# A bare number is usually formatting — a numbered step, a list marker, a
# citation index. It becomes a CLAIM when it sits next to something that gives
# it meaning. Detecting the unit rather than the digit is what keeps a
# five-step procedure from being treated as five factual assertions.
_UNITS: list[tuple[str, re.Pattern[str]]] = [
    ("fee", re.compile(
        r"دينار|دنانير|شيكل|شواقل|دولار|رسوم|رسم|قسط|اقساط|تكلفه|سعر|مبلغ"
        r"|\bJDs?\b|\bNIS\b|\bILS\b|\bUSD\b|\bshekels?\b|\bdinars?\b"
        r"|\bfees?\b|\btuition\b|\bcost\b|\bprice\b|\bpayment\b|[$₪]",
        re.I)),
    ("hours", re.compile(
        r"ساعه|ساعات|ساعة|معتمده|معتمدة|وحده\s*دراسيه"
        r"|\bcredits?\b|\bcredit\s*hours?\b|\bhours?\b",
        re.I)),
    # "بوابه"/"بوابات" deliberately excluded: in this corpus they overwhelmingly
    # mean the Ritaj *portal* ("بوابة ريتاج"), not a physical campus gate, and
    # every "1. ... على بوابة ريتاج ..." step the system prompt itself asks the
    # model to write (numbered procedures) put a step marker within _CONTEXT of
    # the word — misreading the step number as a claim about a count of gates
    # and withholding an otherwise correct, fully-cited answer.
    ("count", re.compile(
        r"مدخل|مداخل|كليه|كليات|قسم|اقسام|مبنى|مباني|طابق|طوابق"
        r"|\bgates?\b|\bentrances?\b|\bfaculty\b|\bfaculties\b|\bdepartments?\b"
        r"|\bbuildings?\b|\bfloors?\b",
        re.I)),
    ("phone", re.compile(
        r"هاتف|تلفون|جوال|فاكس|تحويله|رقم"
        r"|\bphone\b|\btel\b|\bfax\b|\bext(?:ension)?\b|\bmobile\b",
        re.I)),
]

# A four-digit year, or a written date, is a claim on its own — it needs no
# neighbouring unit word to be a factual assertion about when something happens.
_YEAR = re.compile(r"\b(?:19|20)\d{2}\b")
_LONG_RUN = re.compile(r"\d{7,}")

# A numbered list/step marker — "1.", "2)" — at the start of a line is
# formatting, never a factual claim, no matter what word follows it on that
# line. Matched and excluded BEFORE the unit-proximity check runs, so a
# procedure's own step numbers can never be misread as a count/fee/hours/phone
# claim just because a source-derived word (e.g. "بوابة ريتاج", the Ritaj
# *portal*, or "ساعات مكتبية", *office* hours) happens to follow within
# _CONTEXT characters. Capped at two digits: procedures don't run to 100 steps.
_LIST_MARKER = re.compile(r"(?:^|\n)\s*(\d{1,2})[.\)]\s")

# How far either side of a number to look for the word that gives it meaning.
# One short clause: wide enough for «125 ديناراً أردنياً للساعة المعتمدة»,
# narrow enough that the next sentence's units do not bleed in.
_CONTEXT = 40

# Citation markers are ours, not claims — including a multi-source citation in
# one bracket ([1، 2] / [1, 2]), which is how the model naturally writes it,
# especially in Arabic. Matching only [N] left the "2" in "[1، 2]" unstripped,
# so it was then scanned as a bare number and reported as an invented fact.
_CITE = re.compile(r"\[\s*\d+(?:\s*[,،]\s*\d+)*\s*\]")


@dataclass
class Claim:
    """One number the answer asserts, and what kind of thing it claims to be."""

    value: str
    kind: str
    context: str = ""


@dataclass
class Review:
    """The verdict on one finished answer."""

    ok: bool
    reason: str = ""
    unsupported: list[Claim] = field(default_factory=list)
    conflicts: list[str] = field(default_factory=list)
    claims: list[Claim] = field(default_factory=list)

    def as_dict(self) -> dict:
        return {
            "ok": self.ok,
            "reason": self.reason,
            "numeric_claims": len(self.claims),
            "unsupported_numbers": [
                {"value": c.value, "kind": c.kind} for c in self.unsupported
            ],
            "conflicts": list(self.conflicts),
        }


def _normalize(text: str) -> str:
    """Digits folded to ASCII and separators removed, for comparison only."""
    return _SEPARATORS.sub("", arabic.normalize_light(text or ""))


def _canonical(value: str) -> str:
    """A number as a comparable string: no separators, no trailing zeros."""
    cleaned = _SEPARATORS.sub("", value)
    try:
        number = float(cleaned)
    except ValueError:
        return cleaned
    if number.is_integer():
        return str(int(number))
    return ("%f" % number).rstrip("0").rstrip(".")


def _unit_spans(text: str) -> list[tuple[int, int, int, str]]:
    """(start, end, rank, kind) for every unit word in `text`, once per text."""
    spans = []
    for rank, (name, pattern) in enumerate(_UNITS):
        for match in pattern.finditer(text):
            spans.append((match.start(), match.end(), rank, name))
    return spans


def _nearest_kind(spans, start: int, end: int) -> str | None:
    """The unit word closest to this number, or None if none is close enough.

    Nearest, not first-listed. "the rate is 125 JD per credit hour, the plan is
    160 credits" has both a currency word and a credit word inside either
    number's window, and taking whichever unit happened to be earlier in the
    table labelled 160 as a FEE — which then looked for it among the fees, and
    reported an unsupported figure for a number that was right there. Distance
    is the only thing that distinguishes them.
    """
    best: tuple[int, int, str] | None = None
    for span_start, span_end, rank, kind in spans:
        if span_end <= start:
            gap = start - span_end
        elif span_start >= end:
            gap = span_start - end
        else:
            gap = 0
        if gap > _CONTEXT:
            continue
        candidate = (gap, rank, kind)
        if best is None or candidate < best:
            best = candidate
    return best[2] if best else None


def claims_in(answer: str) -> list[Claim]:
    """Every number the answer asserts as a fact, with the kind it claims.

    Numbers with no unit nearby are skipped: a numbered step, a list marker or
    an index is formatting, and treating "3." in "3. Pay the fee" as a factual
    claim would abstain on every procedure the assistant can answer.
    """
    text = _normalize(_CITE.sub(" ", answer or ""))
    spans = _unit_spans(text)
    list_markers = {m.span(1) for m in _LIST_MARKER.finditer(text)}
    out: list[Claim] = []
    seen: set[tuple[str, str]] = set()
    for match in _NUMBER.finditer(text):
        if (match.start(), match.end()) in list_markers:
            continue
        raw = match.group(0)
        value = _canonical(raw)
        if _YEAR.fullmatch(raw):
            kind = "date"
        elif _LONG_RUN.fullmatch(raw.replace(",", "")):
            kind = "phone"
        else:
            kind = _nearest_kind(spans, match.start(), match.end())
        if kind is None:
            continue
        if (value, kind) in seen:
            continue
        seen.add((value, kind))
        window = text[max(0, match.start() - _CONTEXT):match.end() + _CONTEXT]
        out.append(Claim(value=value, kind=kind, context=window.strip()))
    return out


def _numbers_in_sources(passages: list[tuple[str, dict]]) -> set[str]:
    """Every number that appears in the given source text, canonicalized."""
    found: set[str] = set()
    for text, _meta in passages:
        for match in _NUMBER.finditer(_normalize(text)):
            found.add(_canonical(match.group(0)))
    return found


def _conflicts(metas: list[dict], kinds: set[str], on: date | None = None) -> list[str]:
    """Reasons the cited sources cannot be combined into one answer.

    Only checked for the fact kinds the answer actually asserts: two records
    from different programs are perfectly fine behind a procedural answer that
    quotes no figure at all.
    """
    out: list[str] = []
    if not (kinds & {"fee", "hours", "count"}):
        return out

    def described(meta: dict) -> tuple[str, str, str]:
        return (
            str(meta.get("fact_type") or ""),
            str(meta.get("program_id") or ""),
            str(meta.get("cohort") or ""),
        )

    typed = [described(m) for m in metas if m.get("fact_type")]

    # Two records of the same kind describing different programs or different
    # intake years. Presenting either as the answer is a coin flip on which one
    # the student meant.
    by_kind: dict[str, set[tuple[str, str]]] = {}
    for fact_type, program, cohort in typed:
        if fact_type in ("prose", ""):
            continue
        by_kind.setdefault(fact_type, set()).add((program, cohort))
    for fact_type, entities in by_kind.items():
        if len(entities) > 1:
            out.append(
                f"cited sources give {fact_type} for more than one "
                f"program/period: {sorted(entities)}"
            )

    # A per-credit rate and a plan total that do not agree on program and period
    # are two unrelated facts. Multiplying them is how a program's "total cost"
    # gets invented — and the number that comes out exists in no source, which
    # the unsupported-number check catches independently. This names the cause.
    rates = {(p, c) for t, p, c in typed if t == "fee-per-credit"}
    totals = {(p, c) for t, p, c in typed if t == "plan-total-hours"}
    if rates and totals and not (rates & totals):
        out.append(
            "a per-credit rate and a plan total were cited together without "
            "sharing a program and period — they describe different things"
        )

    # Disjoint effective windows, when the answer quotes a figure.
    windows = []
    for meta in metas:
        start = source_policy._parse_date(meta.get("effective_from"))
        end = source_policy._parse_date(meta.get("effective_to"))
        if start or end:
            windows.append((start, end, meta.get("source")))
    for i in range(len(windows)):
        for j in range(i + 1, len(windows)):
            a_start, a_end, a_id = windows[i]
            b_start, b_end, b_id = windows[j]
            if (a_end and b_start and a_end < b_start) or (b_end and a_start and b_end < a_start):
                out.append(
                    f"cited sources {a_id!r} and {b_id!r} apply to periods that "
                    "never overlap"
                )
    return out


CLARIFY_EN = (
    "I can't answer that with confidence. The approved Ritaj sources I have "
    "don't state that figure for the specific program and year you're asking "
    "about — and I won't calculate one, because a number I worked out is not a "
    "number the university published. Please check with Registration & "
    "Admission, or the department, for the exact figure."
)
CLARIFY_AR = (
    "لا أستطيع الإجابة عن هذا بثقة. المصادر المعتمدة من ريتاج المتوفرة لدي لا "
    "تذكر هذا الرقم للبرنامج والسنة المحددين في سؤالك — ولن أحسبه بنفسي، لأن "
    "رقماً استنتجته ليس رقماً نشرته الجامعة. يرجى مراجعة دائرة التسجيل والقبول "
    "أو القسم المختص للحصول على الرقم الدقيق."
)


def clarification(question: str) -> str:
    """The abstention text, in the language of the question."""
    from .generate import localized  # noqa: PLC0415 — avoids an import cycle

    return localized(CLARIFY_EN, CLARIFY_AR, question)


def review(
    answer: str,
    passages: list[tuple[str, dict]],
    on: date | None = None,
) -> Review:
    """Whether this answer's numbers are actually in the sources it cites.

    Support is judged against the CITED passages when the answer cites any, and
    against the whole retrieved set otherwise — an uncited answer is already
    flagged by `answer_checks`, and judging it against nothing would abstain on
    every answer the model forgot to mark up.
    """
    claims = claims_in(answer)
    if not claims:
        return Review(ok=True, claims=[])

    indices = cited_indices(answer, len(passages))
    considered = [passages[i] for i in indices] if indices else list(passages)
    available = _numbers_in_sources(considered)

    unsupported = [claim for claim in claims if claim.value not in available]
    conflicts = _conflicts([meta for _, meta in considered],
                           {claim.kind for claim in claims}, on)

    if unsupported:
        kinds = ", ".join(sorted({claim.kind for claim in unsupported}))
        values = ", ".join(claim.value for claim in unsupported)
        return Review(
            ok=False,
            reason=f"unsupported {kinds} figure(s) not present in any cited source: {values}",
            unsupported=unsupported, conflicts=conflicts, claims=claims,
        )
    if conflicts:
        return Review(
            ok=False,
            reason="; ".join(conflicts),
            conflicts=conflicts, claims=claims,
        )
    return Review(ok=True, claims=claims)
