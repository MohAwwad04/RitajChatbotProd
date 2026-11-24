"""Deterministic navigation — the model may name an action, never a destination.

The rule this module exists to enforce (ADR-002): a plausible answer must not be
able to move the student's browser. So generation and navigation are separate
paths, and they meet only at an **action id**:

    question -> resolver -> action id -> registry -> reviewed URL

The LLM's largest possible contribution is choosing an id that a human already
approved. It cannot emit a URL, cannot invent a path, and cannot reach a host
other than `ritaj.birzeit.edu`. If an id does not exist in the registry, nothing
happens.

Resolution is deterministic and ordered (roadmap §6.2):

    1. exact intent/alias match, Arabic or English
    2. a reviewed action referenced by the retrieved sources, above a threshold
    3. (optional, disabled) a model tool-call returning an action id only
    4. otherwise: no navigation, just source links

Every destination is validated twice — here, and again in the extension before
`chrome.tabs.create()` (chrome-extension/navigation.js). Server-side validation
alone would mean a compromised or spoofed backend could steer the browser, which
is precisely the authority this design withholds from the model.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from urllib.parse import parse_qsl, urlparse, urlunparse

from . import arabic

ALLOWED_HOST = "ritaj.birzeit.edu"
ALLOWED_SCHEME = "https"

REGISTRY_PATH = Path(__file__).resolve().parents[2] / "data" / "navigation.yaml"

# Confidence below which a retrieval-derived action is not offered. Deliberately
# high: navigation precision is held to 100% on the release set because a wrong
# destination changes browser state, not just what the student is told.
DEFAULT_MIN_CONFIDENCE = 0.75


@dataclass
class Action:
    """One reviewed navigation destination."""

    id: str
    label_ar: str
    label_en: str
    destination: str
    auth_required: bool = False
    requires_confirmation: bool = True
    enabled: bool = True
    intents_ar: list[str] = field(default_factory=list)
    intents_en: list[str] = field(default_factory=list)
    safe_query_keys: list[str] = field(default_factory=list)
    min_confidence: float = DEFAULT_MIN_CONFIDENCE
    source_ids: list[str] = field(default_factory=list)
    # Visible labels in Ritaj's own menu or site map. These are navigation
    # evidence, never model-written instructions.
    path_en: list[str] = field(default_factory=list)
    path_ar: list[str] = field(default_factory=list)
    owner: str = ""
    approved_by: str = ""

    def label(self, locale: str = "en") -> str:
        return self.label_ar if locale == "ar" else self.label_en

    def payload(self, locale: str = "en") -> dict:
        """The `navigation` SSE event's action object."""
        return {
            "id": self.id,
            "label": self.label(locale),
            "url": self.destination,
            "auth_required": self.auth_required,
            "requires_confirmation": self.requires_confirmation,
        }

    def directions(self, locale: str = "en") -> str:
        path = self.path_ar if locale == "ar" else self.path_en
        if not path:
            return "افتح الصفحة من الزر أدناه." if locale == "ar" else "Open the page with the button below."
        if locale == "ar":
            return "في ريتاج: " + "، ثم ".join(f"اضغط «{label}»" for label in path) + "."
        return "In Ritaj, " + ", then ".join(f'click "{label}"' for label in path) + "."


# --- URL policy --------------------------------------------------------------
def _structural_problem(url: str) -> str | None:
    """Why `url` can never be a destination, independent of the registry."""
    if not url or not isinstance(url, str):
        return "empty"
    # A scheme-relative URL ("//host/path") inherits the page's scheme and is a
    # classic way to smuggle a different host past a naive check.
    if url.startswith("//"):
        return "scheme-relative"
    try:
        parsed = urlparse(url)
    except ValueError as exc:
        return f"unparseable ({exc})"
    if parsed.scheme != ALLOWED_SCHEME:
        return f"scheme must be https, got {parsed.scheme or '(none)'!r}"
    if parsed.username or parsed.password:
        return "embedded credentials"
    host = (parsed.hostname or "").lower()
    if host != ALLOWED_HOST:
        # Covers www.birzeit.edu, sibling subdomains, suffix tricks
        # (ritaj.birzeit.edu.attacker.test) and punycode homoglyphs, because
        # nothing but an exact match is accepted.
        return f"host must be exactly {ALLOWED_HOST}, got {host or '(none)'!r}"
    if parsed.port not in (None, 443):
        return f"non-standard port {parsed.port}"
    if parsed.fragment:
        return "fragments are not allowed"
    if ".." in parsed.path:
        return "path traversal"
    if "%2e" in url.lower():
        return "encoded dot in path"
    # A URL is opened by a browser, so anything that could be re-parsed as a
    # different target is refused rather than normalised.
    if any(ch in url for ch in ("\\", "\n", "\r", "\t", " ")):
        return "contains whitespace or a backslash"
    return None


def canonical(url: str) -> str:
    """Normalized form used for registry comparison (drops trailing-slash noise)."""
    parsed = urlparse(url)
    path = parsed.path or "/"
    if len(path) > 1 and path.endswith("/"):
        path = path.rstrip("/")
    return urlunparse((parsed.scheme, (parsed.hostname or "").lower(), path,
                       "", parsed.query, ""))


def validate_destination(url: str, action: Action | None = None) -> str | None:
    """The URL if it may be opened, else None.

    With `action`, the URL must be that action's registered destination (same
    path, and only query keys the action declares safe). Without one, it must
    match *some* registered action — an unregistered path on the right host is
    still not a destination this product will open.
    """
    if _structural_problem(url) is not None:
        return None

    parsed = urlparse(url)
    query_keys = {k for k, _ in parse_qsl(parsed.query, keep_blank_values=True)}

    candidates = [action] if action is not None else list(load_registry().values())
    for candidate in candidates:
        if candidate is None or not candidate.enabled:
            continue
        registered = urlparse(candidate.destination)
        if canonical(url).split("?")[0] != canonical(candidate.destination).split("?")[0]:
            continue
        if registered.path.rstrip("/") != parsed.path.rstrip("/"):
            continue
        registered_query = parse_qsl(registered.query, keep_blank_values=True)
        actual_query = parse_qsl(parsed.query, keep_blank_values=True)
        if any((key, value) not in actual_query for key, value in registered_query):
            continue
        if any(key in dict(registered_query) and dict(registered_query)[key] != value
               for key, value in actual_query):
            continue
        if not query_keys <= set(candidate.safe_query_keys):
            continue
        return url
    return None


# --- registry ----------------------------------------------------------------
@lru_cache(maxsize=1)
def load_registry(path: str | None = None) -> dict[str, Action]:
    """id -> Action for every valid, enabled entry.

    Invalid entries are dropped, not raised on: the registry is loaded at
    request time, and one malformed row must not take chat down. The build-time
    gate (scripts/check_navigation.py) is where a bad row fails loudly.
    """
    target = Path(path) if path else REGISTRY_PATH
    if not target.exists():
        return {}
    import yaml  # noqa: PLC0415

    try:
        data = yaml.safe_load(target.read_text(encoding="utf-8")) or []
    except Exception:  # noqa: BLE001 — a broken file disables navigation, not chat
        return {}
    if not isinstance(data, list):
        return {}

    registry: dict[str, Action] = {}
    for record in data:
        if not isinstance(record, dict):
            continue
        try:
            action = Action(**{k: v for k, v in record.items()
                               if k in Action.__dataclass_fields__})
        except TypeError:
            continue
        if problems(action):
            continue
        registry[action.id] = action
    return registry


def problems(action: Action) -> list[str]:
    """Policy violations for one registry entry. Empty list = usable."""
    out: list[str] = []
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{2,63}", action.id or ""):
        out.append("id must be lowercase kebab-case")
    problem = _structural_problem(action.destination)
    if problem:
        out.append(f"destination: {problem}")
    if not action.label_ar or not action.label_en:
        out.append("both label_ar and label_en are required")
    if any(not isinstance(part, str) or not part.strip() for part in action.path_en + action.path_ar):
        out.append("navigation path labels must be non-empty strings")
    if not action.approved_by:
        out.append("an action must name who approved it")
    if not (0.0 <= action.min_confidence <= 1.0):
        out.append("min_confidence must be between 0 and 1")
    return out


def reload_registry() -> None:
    load_registry.cache_clear()
    declared_count.cache_clear()
    registry_version.cache_clear()


@lru_cache(maxsize=1)
def registry_version() -> str:
    """Short content hash of the ENABLED registry.

    A client (the extension) ships a bundled copy of the destinations so the
    page-finder keeps working with the backend unreachable. It needs to know
    whether its copy is the current one, and a file mtime cannot tell it that —
    a redeploy touches every file, and a rebuilt container has no history.

    Hashing only the fields a client actually renders and validates means a
    comment edit or a reordered key does not invalidate a correct cache, while
    any change to a destination, a label or an intent phrase does. Disabled
    actions are excluded because a client is never told about them.
    """
    import hashlib  # noqa: PLC0415

    payload = [
        (
            a.id, a.label_ar, a.label_en, a.destination,
            a.auth_required, a.requires_confirmation,
            tuple(a.intents_ar), tuple(a.intents_en), a.min_confidence,
            tuple(a.path_ar), tuple(a.path_en),
        )
        for a in sorted(
            (a for a in load_registry().values() if a.enabled), key=lambda a: a.id
        )
    ]
    digest = hashlib.sha256(repr(payload).encode("utf-8")).hexdigest()
    return digest[:12]


@lru_cache(maxsize=1)
def declared_count(path: str | None = None) -> int:
    """How many actions the file declares, including unusable ones.

    `load_registry()` deliberately drops an entry that names no approver, so its
    length answers "how many destinations work", not "how many exist". /capabilities
    needs the difference to say *five destinations are awaiting approval* rather
    than silently showing an empty list, which reads as "this feature does not
    exist" instead of "nobody has approved it yet".
    """
    target = Path(path) if path else REGISTRY_PATH
    if not target.exists():
        return 0
    import yaml  # noqa: PLC0415

    try:
        data = yaml.safe_load(target.read_text(encoding="utf-8")) or []
    except Exception:  # noqa: BLE001 — same reasoning as load_registry
        return 0
    return sum(1 for record in data if isinstance(record, dict)) if isinstance(data, list) else 0


def get(action_id: str) -> Action | None:
    """Resolve an action id — the only thing a model is ever allowed to produce."""
    action = load_registry().get(action_id or "")
    return action if action and action.enabled else None


# --- resolution --------------------------------------------------------------
def _normalize(text: str) -> str:
    """Fold a question and a reviewed phrase to one comparable form.

    The whitespace collapse is load-bearing, not tidiness. Replacing punctuation
    with a space turns "open, the academic calendar" into "open  the academic
    calendar" — two spaces — and the reviewed phrase "open the academic calendar"
    is then neither equal to it nor contained in it, so a question with a comma
    in it resolved to nothing at all. Trailing punctuation never showed the bug
    because `.strip()` hid it, which is why it survived the 22-case eval set.

    Found by tests/test_resolver_parity.py: the JavaScript resolver in the
    extension collapsed runs and the Python one did not, and the two
    implementations disagreeing is exactly what that test exists to surface.
    """
    text = arabic.normalize_light(text or "").lower()
    # Arabic punctuation has to go first. The class below preserves U+0600-U+06FF
    # so Arabic *letters* survive, but the comma, semicolon and question mark
    # live in that same block — so «افتح، تسجيل المساقات» kept its comma glued to
    # the first word and matched nothing. On an Arabic-first product that is the
    # more damaging half of this bug. (The tashkeel in 0610-061A are already gone
    # by here: arabic.normalize_light strips them.)
    text = re.sub(r"[،؍؛؞؟٪٫٬٭۔]+", " ", text)
    text = re.sub(r"[^\w\s؀-ۿ]+", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def _intent_match(question: str, action: Action) -> float:
    """Confidence that `question` asks for this action, from its phrase list.

    Phrase containment rather than similarity: the registry's intents are
    reviewed strings, and a deterministic match is auditable — a reviewer can
    say exactly which phrase fired. A learned matcher would put the destination
    back under the model's influence, which is the thing being avoided.
    """
    normalized = _normalize(question)
    if not normalized:
        return 0.0
    best = 0.0
    for phrase in list(action.intents_ar) + list(action.intents_en):
        candidate = _normalize(phrase)
        if not candidate:
            continue
        if normalized == candidate:
            return 1.0
        if candidate in normalized:
            # Longer phrases are more specific, so they earn more confidence.
            best = max(best, min(0.95, 0.7 + 0.05 * len(candidate.split())))
    return best


_ROUTE_STOPWORDS = {
    "a", "an", "and", "at", "can", "do", "find", "for", "from", "get",
    "how", "i", "in", "is", "me", "my", "of", "on", "open", "page",
    "please", "request", "ritaj", "show", "the", "to", "view", "where",
    "اين", "افتح", "اعرض", "انا", "اريد", "بدي", "طلب", "عن", "في",
    "كيف", "ما", "من", "وين", "صفحه",
}


def _route_terms(text: str) -> set[str]:
    """Distinctive words a student and a reviewed route may share."""
    return {
        word for token in _normalize(text).split()
        if (word := arabic.strip_article(token)) not in _ROUTE_STOPWORDS
        and len(word) > 2 and not word.isdigit()
    }


def _source_topic_match(question: str, action: Action,
                        registry: dict[str, Action]) -> bool:
    """Do not turn a merely similar route note into an unrelated Open button.

    The cross-encoder scores general similarity; "academic calendar" once
    scored Course Schedule highly, and "open Ritaj" scored Student Employment.
    A source-derived action needs at least one topic term shared with the
    question that belongs to no other enabled action. Ambiguous topics fall
    back to the reviewed Site Map instead of guessing a destination.
    """
    if re.search(r"\b(write|compose|draft|translate|definition|meaning)\b|"
                 r"(اكتب|كتابه|ترجم|معني|تعريف)", _normalize(question)):
        return False
    terms = _route_terms(" ".join([action.label_en, action.label_ar,
                                   *action.intents_en, *action.intents_ar]))
    others: set[str] = set()
    for other in registry.values():
        if other.enabled and other.id != action.id:
            others.update(_route_terms(" ".join([other.label_en, other.label_ar,
                                                 *other.intents_en, *other.intents_ar])))
    return bool(_route_terms(question) & (terms - others))


def _intent_agrees(question: str, action: Action) -> bool:
    """Two independent signals name the same reviewed page.

    The topic check above needs the student's exact word in the page's labels,
    which rejects ordinary vocabulary ("drop" for Withdraw, «انسحب», «شكوى»)
    and any page sharing words with another ("final exam"). A reviewed route
    intent (data/query_intents.yaml) matching the question, AND retrieval
    ranking that same page's own route note first, is stronger evidence than a
    shared word — and still cannot name a page outside this registry. The
    write/translate guard still applies.
    """
    from . import intent  # noqa: PLC0415 — intent does not import navigation

    if re.search(r"\b(write|compose|draft|translate|definition|meaning)\b|"
                 r"(اكتب|كتابه|ترجم|معني|تعريف)", _normalize(question)):
        return False
    hit = intent.classify(question)
    return bool(hit and hit.route == action.id)


def _intent_conflicts(question: str, action: Action) -> bool:
    """A reviewed intent says this question is about something ELSE.

    «نسيت كلمه المرور» is recognised as password-recovery (a page that is not
    enabled); the Change Password note shares its words, but that page needs
    the very sign-in the student has lost. When the reviewed layer has named
    the need and it is not this page, a word overlap must not override it.
    """
    from . import intent  # noqa: PLC0415

    hit = intent.classify(question)
    return bool(hit and hit.route != action.id)


def resolve(
    question: str,
    passages: list[tuple[str, dict]] | None = None,
    locale: str = "en",
) -> dict | None:
    """Return the `navigation` event's action payload, or None.

    None is the common and correct outcome. An action is only offered when a
    reviewed intent phrase matched, or when the retrieved sources point at
    exactly one reviewed action — never as a guess.
    """
    registry = load_registry()
    if not registry:
        return None

    # 1. Explicit intent match, in either language.
    scored = [
        (action, _intent_match(question, action))
        for action in registry.values()
        if action.enabled
    ]
    scored.sort(key=lambda pair: pair[1], reverse=True)
    if scored and scored[0][1] >= scored[0][0].min_confidence:
        best, confidence = scored[0]
        # Ambiguity: two actions matched about equally well. Offering one would
        # be a coin flip on something that changes browser state.
        if len(scored) > 1 and abs(scored[1][1] - confidence) < 0.05:
            return None
        return {**best.payload(locale), "confidence": round(confidence, 2),
                "matched": "intent"}

    # 2. The retrieved sources reference exactly one reviewed action.
    if passages:
        source_ids = {meta.get("source") for _, meta in passages if meta.get("source")}
        referenced = [
            action for action in registry.values()
            if action.enabled and source_ids & set(action.source_ids)
        ]
        if len(referenced) == 1:
            action = referenced[0]
            if _intent_conflicts(question, action):
                return None
            if _source_topic_match(question, action, registry) or _intent_agrees(question, action):
                return {**action.payload(locale), "confidence": 0.8, "matched": "source"}

    # 3. A model tool-call returning an action id is designed for but not
    #    enabled: it needs the release evaluation set's 20 navigation cases to
    #    demonstrate 100% destination precision first, and those cannot be
    #    written until an approved corpus exists.
    return None
