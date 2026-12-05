"""Session metrics: mispricing against the benchmark FV*, and LLM usage.

`rad` and `rd` measure mispricing. `llm_summary` adds up what the LLM seats
of a session did and cost, from the `llm_call` events in its log.

The **invalid-action rate** is rejected actions divided by attempted
actions. An attempted action is an order or cancel that an LLM seat sent to
the session; a rejected one broke a market rule and was logged as a `reject`
event. This is the number Gate 1 uses.

Two things are reported separately and are not part of that rate:

- an **unusable reply** is a model reply the trader could not turn into
  actions at all (outcome `invalid` or `truncated`), so nothing was
  attempted;
- a **refusal** is a call the model declined.
"""

from __future__ import annotations

from dataclasses import dataclass

from market_arena.agents.llm_trader import LLM_CALL_EVENT
from market_arena.session import SessionResult

_UNUSABLE_OUTCOMES = ("invalid", "truncated")
_ACTION_EVENTS = ("order", "cancel", "reject")


@dataclass(frozen=True)
class LLMSummary:
    """Totals over the `llm_call` events of one session.

    `outcomes` maps each outcome that occurred to its count. A turn that
    asks for nothing attempts no actions. `idle_turns` counts the calls that
    led to no attempted action, whatever the reason. `thinking_tokens` is part of
    `output_tokens`, and counts only the calls where the API reported it.
    `input_tokens` excludes tokens read from or written to the cache.
    """

    calls: int
    outcomes: dict[str, int]
    attempted_actions: int
    rejected_actions: int
    idle_turns: int
    input_tokens: int
    output_tokens: int
    thinking_tokens: int
    cache_read_tokens: int
    cache_write_tokens: int
    cost_usd: float
    latency_s: float

    @property
    def unusable_replies(self) -> int:
        """Replies that could not be turned into actions (not counting refusals)."""
        return sum(self.outcomes.get(outcome, 0) for outcome in _UNUSABLE_OUTCOMES)

    @property
    def refusals(self) -> int:
        """Calls the model declined."""
        return self.outcomes.get("refusal", 0)

    @property
    def unusable_reply_rate(self) -> float | None:
        """Unusable replies per call; None if there were no calls."""
        return self.unusable_replies / self.calls if self.calls else None

    @property
    def invalid_action_rate(self) -> float | None:
        """Rejected actions per attempted action; None if none were attempted."""
        return self.rejected_actions / self.attempted_actions if self.attempted_actions else None

    @property
    def idle_turn_rate(self) -> float | None:
        """Share of calls that led to no attempted action; None if there were no calls."""
        return self.idle_turns / self.calls if self.calls else None


def filled_prices(tick_prices: list[float | None]) -> list[float]:
    """Carry the last trade price forward over ticks with no trade.

    Ticks before the first trade are dropped.
    """
    out: list[float] = []
    last: float | None = None
    for p in tick_prices:
        if p is not None:
            last = p
        if last is not None:
            out.append(last)
    return out


def rad(result: SessionResult) -> float | None:
    """Relative absolute deviation: mean |P_t - FV*| / FV*."""
    prices = filled_prices(result.tick_prices)
    if not prices:
        return None
    fv = result.scenario.benchmark
    return sum(abs(p - fv) for p in prices) / (len(prices) * fv)


def rd(result: SessionResult) -> float | None:
    """Relative deviation: mean (P_t - FV*) / FV*. Positive means overpriced."""
    prices = filled_prices(result.tick_prices)
    if not prices:
        return None
    fv = result.scenario.benchmark
    return sum(p - fv for p in prices) / (len(prices) * fv)


def llm_summary(result: SessionResult) -> LLMSummary:
    """Add up the calls, outcomes, actions, tokens and cost of the LLM seats.

    An LLM seat is any seat with at least one `llm_call` event. A session
    with none gives a summary of zeros.
    """
    calls = [e for e in result.events if e["kind"] == LLM_CALL_EVENT]
    llm_seats = {e["seat"] for e in calls}
    actions = [e for e in result.events if e["kind"] in _ACTION_EVENTS and e["seat"] in llm_seats]
    outcomes: dict[str, int] = {}
    for call in calls:
        outcomes[call["outcome"]] = outcomes.get(call["outcome"], 0) + 1
    return LLMSummary(
        calls=len(calls),
        outcomes=outcomes,
        attempted_actions=len(actions),
        rejected_actions=sum(1 for e in actions if e["kind"] == "reject"),
        idle_turns=sum(1 for call in calls if call["n_actions"] == 0),
        input_tokens=sum(e["input_tokens"] for e in calls),
        output_tokens=sum(e["output_tokens"] for e in calls),
        thinking_tokens=sum(e["thinking_tokens"] or 0 for e in calls),
        cache_read_tokens=sum(e["cache_read_tokens"] for e in calls),
        cache_write_tokens=sum(e["cache_write_tokens"] for e in calls),
        cost_usd=sum(e["cost_usd"] for e in calls),
        latency_s=sum(e["latency_s"] for e in calls),
    )
