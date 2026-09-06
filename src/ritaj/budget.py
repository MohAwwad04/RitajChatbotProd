"""Daily provider budget — spend the free allowance deliberately, not by surprise.

Cloudflare's free Workers AI allocation is 10,000 **neurons** per day. Neurons
are what the provider actually meters and what the dashboard shows, so that is
what this budget counts.

## Why not count answers

The first version counted answers: one `budget.consume()` per reply, with a
limit of 180. That was wrong twice.

  * **It missed calls.** `generate.condense()` makes its own provider call to
    rewrite a follow-up into a standalone question. Every follow-up therefore
    cost two calls and was billed as one, so the budget silently under-counted
    on exactly the traffic a real conversation produces.
  * **It assumed a fixed price.** A request's cost is dominated by its prompt.
    A short question with no history costs a fraction of a long one with six
    turns of context and a full source set — counting them the same is wrong by
    close to an order of magnitude in either direction.

Metering the provider's own `usage` block fixes both: the count is taken where
the call happens (`llm.py`), so nothing can forget to report, and it is
proportional to what is actually spent.

## The conversion

Cloudflare publishes Gemma 4 26B A4B at **$0.10 per million input tokens** and
**$0.30 per million output tokens** (verified 2026-08-05), and Workers Paid
bills neurons at **$0.011 per 1,000**. So:

    input   $0.10/M  ÷ $0.011/1000  =   9,091 neurons per million input tokens
    output  $0.30/M  ÷ $0.011/1000  =  27,273 neurons per million output tokens

A representative RAG request — 4,000 input + 500 output tokens — is therefore
about 36 + 14 = **50 neurons**, and the 10,000/day allowance is roughly 200 such
answers. Both rates are configurable, because a provider price change would
otherwise silently invalidate the budget.

Note: Cloudflare does not publish a neurons-per-token figure for this model
directly; the values above are derived from its published dollar prices. There
have been community reports of billing discrepancies on this model, so treat the
budget as a guard rail and reconcile against the provider dashboard during the
pilot rather than trusting it as an exact meter.

Counting is in-process and resets at UTC midnight. A restart loses the count,
which is the safe direction: the provider's own limit is still there as a
backstop, and a restarted service that refused to answer would be worse.
"""

from __future__ import annotations

import threading
from datetime import datetime, timezone

from . import errors
from .config import settings

_lock = threading.Lock()
_day: str | None = None
_neurons = 0.0
_calls = 0
# Claimed by calls that are in flight but have not reported their cost yet. The
# budget is `_neurons + _reserved_neurons`, so a request cannot be admitted on
# an allowance another request is already spending. See Reservation.
_reserved_neurons = 0.0
_reserved_calls = 0

# Rough characters-per-token for the fallback estimate. Deliberately low (i.e.
# pessimistic — more estimated tokens) because Arabic encodes to noticeably more
# tokens per character than English on these tokenizers, and a budget that
# under-estimates is a budget that overruns.
_CHARS_PER_TOKEN = 3.0


def _today() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def _seconds_to_reset() -> int:
    now = datetime.now(timezone.utc)
    midnight = now.replace(hour=0, minute=0, second=0, microsecond=0)
    return int((midnight.timestamp() + 86400) - now.timestamp())


def neurons_for(prompt_tokens: int, completion_tokens: int) -> float:
    """Neuron cost of one call, from the configured per-million rates."""
    return (
        prompt_tokens / 1_000_000 * settings.neurons_per_m_input
        + completion_tokens / 1_000_000 * settings.neurons_per_m_output
    )


def estimate_tokens(text: str) -> int:
    """Token estimate for providers that report no usage (Ollama, llama.cpp)."""
    return max(1, int(len(text) / _CHARS_PER_TOKEN))


def _roll() -> None:
    """Reset the counters when the UTC day changes. Caller holds the lock."""
    global _day, _neurons, _calls
    today = _today()
    if _day != today:
        _day = today
        _neurons = 0.0
        _calls = 0


def _exhausted_locked() -> errors.PublicError | None:
    """The refusal for today's state, or None. Caller holds the lock."""
    limit = settings.llm_daily_neuron_budget
    if limit > 0 and _neurons + _reserved_neurons >= limit:
        return errors.LLM_BUDGET_EXHAUSTED(
            detail=f"{_neurons:.0f}+{_reserved_neurons:.0f} reserved/{limit} "
                   "neurons used today",
            retry_after=_seconds_to_reset(),
        )
    call_cap = settings.llm_daily_call_cap
    if call_cap > 0 and _calls + _reserved_calls >= call_cap:
        return errors.LLM_BUDGET_EXHAUSTED(
            detail=f"{_calls}+{_reserved_calls} reserved/{call_cap} provider "
                   "calls used today",
            retry_after=_seconds_to_reset(),
        )
    return None


def check() -> None:
    """Raise LLM_BUDGET_EXHAUSTED when today's allowance is spent.

    A read-only probe: it reports the state without claiming any of it. Used by
    /capabilities to tell a client whether generation is available. It is NOT
    sufficient as admission control — see `reserve()` for why.
    """
    with _lock:
        _roll()
        problem = _exhausted_locked()
    if problem is not None:
        raise problem


def available() -> bool:
    """True when a provider call would be admitted right now."""
    with _lock:
        _roll()
        return _exhausted_locked() is None


class Reservation:
    """One admitted provider call, released when its cost is known.

    ## Why a reservation and not a check

    The budget used to be checked once per HTTP request, in `api._admit`, and
    recorded once per successful provider response. Between those two moments
    the allowance was unclaimed, which broke it in two distinct ways:

      * **A request that makes two calls was admitted on one.** A follow-up
        turn runs `generate.condense` (one call) and then the answer (a second).
        Only the first was checked, so the last remaining unit of budget bought
        two calls, every time.
      * **Concurrent requests all passed the same check.** Ten simultaneous
        requests read the same "not exhausted yet" and all ten proceeded, so the
        cap could be overshot by the whole width of the concurrency limit.

    Reserving closes both: admission and claiming are one atomic step under the
    lock, and the claim is only released when the call's real cost replaces it.
    The reservation is sized with a pessimistic estimate — an overrun is a real
    charge on a metered account, while a slightly conservative budget only means
    refusing the last question of the day a little early.

    Always used as a context manager, so an exception, a timeout or a client
    disconnect cannot strand a reservation and shrink the day's budget until
    the process restarts.
    """

    def __init__(self, estimated_neurons: float):
        self.estimated_neurons = estimated_neurons
        self._settled = False

    def __enter__(self) -> Reservation:
        return self

    def __exit__(self, *_exc) -> None:
        self.release()

    def settle(self, prompt_tokens: int, completion_tokens: int,
               reported_neurons: float | None = None) -> None:
        """Replace the reservation with what the call actually cost."""
        global _reserved_neurons, _reserved_calls, _neurons, _calls
        with _lock:
            if self._settled:
                return
            self._settled = True
            _reserved_neurons -= self.estimated_neurons
            _reserved_calls -= 1
            _roll()
            if reported_neurons is not None and reported_neurons >= 0:
                _neurons += float(reported_neurons)
            else:
                _neurons += neurons_for(prompt_tokens, completion_tokens)
            _calls += 1

    def release(self) -> None:
        """Give the reservation back — the call never reached the provider.

        Deliberately does NOT count a call. A connection that failed before the
        request was accepted cost nothing, and charging for it would make a
        provider outage eat the day's allowance.
        """
        global _reserved_neurons, _reserved_calls
        with _lock:
            if self._settled:
                return
            self._settled = True
            _reserved_neurons -= self.estimated_neurons
            _reserved_calls -= 1


def reserve(messages: list[dict] | None = None, max_tokens: int | None = None
            ) -> Reservation:
    """Admit one provider call and claim its estimated cost, atomically.

    Raises LLM_BUDGET_EXHAUSTED if the day's allowance (including everything
    already reserved by calls in flight) would not cover it.

    The estimate is deliberately pessimistic: the prompt is measured, and the
    completion is assumed to use its whole `max_tokens`. A call that comes in
    cheaper gives the difference straight back at `settle()`.
    """
    prompt_text = "".join(str(m.get("content", "")) for m in (messages or []))
    prompt_tokens = estimate_tokens(prompt_text) if prompt_text else 0
    completion_tokens = max_tokens if max_tokens is not None else 0
    estimate = neurons_for(prompt_tokens, completion_tokens)

    global _reserved_neurons, _reserved_calls
    with _lock:
        _roll()
        problem = _exhausted_locked()
        if problem is not None:
            raise problem
        _reserved_neurons += estimate
        _reserved_calls += 1
    return Reservation(estimate)


def record(prompt_tokens: int, completion_tokens: int,
           reported_neurons: float | None = None) -> None:
    """Record one provider call's usage. Called from llm.py on success.

    Reporting at the call site rather than at the answer site is the point: it
    counts the condense call, any future tool call, and anything else that
    reaches the provider, without each new caller having to remember to.

    `reported_neurons` is Cloudflare's own figure from the usage block, and it
    wins when present. The local formula was checked against it on 2026-08-20
    and reproduces it to eight decimal places (24 prompt / 109 completion
    tokens -> 3.19090909 computed, 3.19090915 reported), so this is not a
    correction — it is insurance against a pricing change silently making the
    constants wrong, which is the kind of drift a budget cannot afford.
    """
    global _neurons, _calls
    with _lock:
        _roll()
        if reported_neurons is not None and reported_neurons >= 0:
            _neurons += float(reported_neurons)
        else:
            _neurons += neurons_for(prompt_tokens, completion_tokens)
        _calls += 1


def record_estimated(prompt_text: str, completion_text: str) -> None:
    """Record a call whose provider returned no usage block."""
    record(estimate_tokens(prompt_text), estimate_tokens(completion_text))


def snapshot() -> dict:
    with _lock:
        _roll()
        limit = settings.llm_daily_neuron_budget
        return {
            "day": _day,
            "neurons_used": round(_neurons, 1),
            "neurons_reserved": round(_reserved_neurons, 1),
            "calls_in_flight": _reserved_calls,
            "neurons_limit": limit,
            "neurons_remaining": (
                round(max(0.0, limit - _neurons - _reserved_neurons), 1)
                if limit > 0 else None
            ),
            "provider_calls": _calls,
            "call_cap": settings.llm_daily_call_cap or None,
            "enabled": limit > 0 or settings.llm_daily_call_cap > 0,
            "rates": {
                "neurons_per_m_input": settings.neurons_per_m_input,
                "neurons_per_m_output": settings.neurons_per_m_output,
            },
        }


def reset_for_tests() -> None:
    global _day, _neurons, _calls, _reserved_neurons, _reserved_calls
    with _lock:
        _day = None
        _neurons = 0.0
        _calls = 0
        _reserved_neurons = 0.0
        _reserved_calls = 0
