"""Runtime-editable calibration parameters.

config.py holds *deployment* settings (URLs, model names) read once from .env.
This module holds the *tunable* pipeline parameters the /admin dashboard can edit
and save at runtime — retrieval breadth, chunking, the grounding threshold, the
generation knobs. Defaults live here; overrides are persisted to calibration.json
in the project root and loaded on startup, so a tuned value survives a restart.

The pipeline reads these live via get(), so most changes take effect on the next
request. The ones that change what's *stored* (chunk size / overlap / strategy)
need a re-index — `requires: "retrain"` in SPEC flags them for the UI.
"""

import json
import threading
from pathlib import Path

from .config import settings

_PATH = Path(settings.calibration_path)
_lock = threading.RLock()

# Default value for every tunable. The keys here are the whole editable surface;
# anything not in this dict is rejected by update() so the file can't grow junk.
DEFAULTS: dict = {
    # Retrieval funnel
    "top_k": 6,
    "candidates": 20,
    "rrf_k": 60,
    # Abstention floor on the reranker's score. The cross-encoder emits an
    # unbounded logit, where ~0 is the decision boundary between "relevant" and
    # "not"; a small negative default keeps genuine-but-weak matches while
    # dropping chunks that merely share vocabulary. Calibrate on the release
    # evaluation set (scripts/eval_threshold.py) before trusting the default.
    "min_relevance": -2.0,
    # Rank penalties applied after reranking (see retrieve.py). Deliberately
    # small: these express a preference, and a hard filter would abstain on
    # questions the corpus can actually answer.
    "expired_penalty": 3.0,
    "language_penalty": 0.5,
    # Navigation-only mode. The reranker-score floor a route note must clear
    # before its page is offered, and whether a question must contain a route
    # word ("where", "وين", "open"…) to reach retrieval at all (1 = required).
    # Defaults were selected on a dev set on 24 Nov 2026 and scored once on a
    # held-out set: see docs/ROUTING_CALIBRATION.md before changing them.
    "nav_min_relevance": 0.05,
    "nav_require_route_words": 0,
    # Chunking (changing these needs a re-index to take effect)
    "chunk_target": 120,
    "chunk_overlap": 20,
    "chunk_strategy": "structure",  # "structure" | "window"
    # Grounding guardrail
    "support_threshold": 0.62,
    "min_claim_words": 4,
    # Generation
    "temperature": 0.2,
    # 2048, not 1024. The configured model reasons before answering and there is
    # no way to stop it: reasoning_effort (low/none), reasoning.effort and
    # thinking.type=disabled were all tested against the live provider on
    # 2026-08-20 and every one was silently ignored — reasoning length did not
    # drop. At 1024 a real RAG question consumed the entire budget on reasoning
    # and returned nothing, and a second one was truncated mid-sentence.
    #
    # Raising the cap costs nothing by itself: billing is on tokens actually
    # produced, so this only spends more on the calls that genuinely need it.
    "max_tokens": 2048,
    # Output budget for the follow-up rewrite (generate.condense). It was 150,
    # hard-coded — on a model that emits `reasoning_content` before `content`
    # and measured ~70% of output on reasoning, 150 tokens is spent thinking and
    # the provider returns 200 OK with empty content. `llm._require_answer`
    # then raises, `condense` swallows it and retrieves on the raw message. So
    # every referential follow-up paid a full provider round trip, in front of
    # the first token, for a rewrite that could not arrive. Same reason
    # max_tokens is 2048 and not 1024; see the note above it.
    #
    # 0 disables the rewrite entirely and retrieves on the student's own words.
    # That is the latency lever: it removes a whole provider round trip from
    # follow-ups, at the cost of "what about the summer term?" being searched
    # for literally. A product decision, so it is a setting and not a default.
    "condense_max_tokens": 640,
    "llm_model": "",  # "" = fall back to config.settings.llm_model
}

# UI metadata: type, bounds, group, whether a re-index is needed, and a hint.
SPEC: list[dict] = [
    {"key": "top_k", "label": "Final top-k", "type": "int", "min": 1, "max": 20,
     "group": "Retrieval", "requires": "live",
     "help": "How many reranked chunks become the answer context."},
    {"key": "candidates", "label": "Candidate pool", "type": "int", "min": 5, "max": 100,
     "group": "Retrieval", "requires": "live",
     "help": "How many chunks each recall stage (dense, BM25) pulls before fusion."},
    {"key": "rrf_k", "label": "RRF k", "type": "int", "min": 1, "max": 200,
     "group": "Retrieval", "requires": "live",
     "help": "Rank-smoothing constant in Reciprocal Rank Fusion (60 is conventional)."},
    {"key": "min_relevance", "label": "Abstention floor", "type": "float",
     "min": -12.0, "max": 12.0, "step": 0.25, "group": "Retrieval", "requires": "live",
     "help": "Min reranker score for a chunk to count as evidence. Nothing above it "
             "means the assistant abstains instead of answering."},
    {"key": "expired_penalty", "label": "Expired-source penalty", "type": "float",
     "min": 0.0, "max": 20.0, "step": 0.5, "group": "Retrieval", "requires": "live",
     "help": "Rank penalty for a source past its effective_to date, unless the "
             "question names that year."},
    {"key": "nav_min_relevance", "label": "Route-note floor (navigation)", "type": "float",
     "min": 0.0, "max": 1.0, "step": 0.01, "group": "Retrieval", "requires": "live",
     "help": "Navigation-only mode: minimum reranker score before a route note's page "
             "is offered. Below it the student gets the Site Map fallback."},
    {"key": "nav_require_route_words", "label": "Require route words (navigation)",
     "type": "int", "min": 0, "max": 1, "group": "Retrieval", "requires": "live",
     "help": "1: a question must contain where/find/open/وين/كيف… to reach retrieval. "
             "0: every in-scope question is searched; the floor and topic check decide."},
    {"key": "language_penalty", "label": "Other-language penalty", "type": "float",
     "min": 0.0, "max": 5.0, "step": 0.1, "group": "Retrieval", "requires": "live",
     "help": "Rank penalty for a source in the other language. Small on purpose — "
             "many Ritaj pages exist in one language only."},
    {"key": "chunk_target", "label": "Chunk size (words)", "type": "int", "min": 40, "max": 600,
     "group": "Chunking", "requires": "retrain",
     "help": "Target words per chunk. ~120 was the benchmarked sweet spot."},
    {"key": "chunk_overlap", "label": "Chunk overlap (words)", "type": "int", "min": 0, "max": 150,
     "group": "Chunking", "requires": "retrain",
     "help": "Word overlap between consecutive chunks (~15% of size)."},
    {"key": "chunk_strategy", "label": "Chunking strategy", "type": "enum",
     "options": ["structure", "window"], "group": "Chunking", "requires": "retrain",
     "help": "structure-aware (split on headings, keep tables/lists whole) vs a blind word window."},
    {"key": "support_threshold", "label": "Grounding threshold", "type": "float",
     "min": 0.0, "max": 1.0, "step": 0.01, "group": "Grounding", "requires": "live",
     "help": "Min cosine(sentence, best source) for a claim to count as supported."},
    {"key": "min_claim_words", "label": "Min claim words", "type": "int", "min": 1, "max": 20,
     "group": "Grounding", "requires": "live",
     "help": "Sentences shorter than this aren't treated as factual claims."},
    {"key": "temperature", "label": "LLM temperature", "type": "float",
     "min": 0.0, "max": 1.5, "step": 0.05, "group": "Generation", "requires": "live",
     "help": "Lower = more faithful/deterministic. 0.2 suits a grounded assistant."},
    # Floor raised from 128 on 2026-08-20. The configured model is a reasoning
    # model: it spends output tokens on `reasoning_content` before writing an
    # answer, measured at ~70% of output on a RAG-shaped call (200 of 285
    # tokens). At 128 the budget is consumed by thinking and the provider
    # returns 200 OK with empty content, so the floor has to leave room for both
    # halves. llm._require_answer catches it if this is somehow bypassed.
    {"key": "max_tokens", "label": "Max answer tokens", "type": "int", "min": 512, "max": 4096,
     "group": "Generation", "requires": "live",
     "help": "Upper bound on answer length."},
    {"key": "condense_max_tokens", "label": "Follow-up rewrite budget", "type": "int",
     "min": 0, "max": 2048, "group": "Generation", "requires": "live",
     "help": "Output tokens for rewriting a follow-up into a standalone question. "
             "Must leave room for the model's reasoning tokens as well as the "
             "rewrite — too low and the call returns nothing but still costs a "
             "round trip. 0 disables it: follow-ups are then retrieved on the "
             "student's own words, which is one provider call faster."},
    {"key": "llm_model", "label": "LLM model tag", "type": "str",
     "group": "Generation", "requires": "live",
     "help": "OpenAI-compatible model id (blank = use the .env default)."},
]

_values: dict = dict(DEFAULTS)


def _coerce(key: str, value):
    """Coerce an incoming JSON value to the type declared for `key`."""
    spec = next((s for s in SPEC if s["key"] == key), None)
    t = spec["type"] if spec else "str"
    if t == "int":
        return int(value)
    if t == "float":
        return float(value)
    if t == "enum":
        return value if value in spec.get("options", []) else _values[key]
    return str(value)


def _load() -> None:
    if not _PATH.exists():
        return
    try:
        stored = json.loads(_PATH.read_text(encoding="utf-8"))
    except (ValueError, OSError):
        return
    with _lock:
        for k, v in stored.items():
            if k in DEFAULTS:
                try:
                    _values[k] = _coerce(k, v)
                except (ValueError, TypeError):
                    pass


def get(key: str):
    return _values[key]


def all_values() -> dict:
    return dict(_values)


def update(new: dict) -> dict:
    """Apply (and persist) a partial settings dict; unknown keys are ignored."""
    with _lock:
        for k, v in new.items():
            if k in DEFAULTS:
                try:
                    _values[k] = _coerce(k, v)
                except (ValueError, TypeError):
                    pass
        _save()
    return all_values()


def reset() -> dict:
    with _lock:
        _values.clear()
        _values.update(DEFAULTS)
        _save()
    return all_values()


def _save() -> None:
    try:
        _PATH.write_text(json.dumps(_values, indent=2), encoding="utf-8")
    except OSError:
        pass


_load()
