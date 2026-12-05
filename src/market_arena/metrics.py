"""Session metrics: mispricing against the benchmark FV*, and LLM usage.

`rad` and `rd` measure mispricing. `llm_summary` adds up what the LLM seats
of a session did and cost, from the `llm_call` events in its log.

Invalid actions are counted in two places, because they fail in two places:

- an **unusable reply** is a model reply the trader could not turn into
  actions at all (outcome `invalid` or `truncated`);
- a **rejected action** is a well-formed action from an LLM seat that broke a
  market rule and was logged by the session as a `reject` event.

`LLMSummary.invalid_action_rate` combines them into the one number Gate 1
uses: of everything the LLM seats tried to do, the share that failed.
Refusals are reported separately and are not part of that rate.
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
    asks for nothing proposes no actions. `thinking_tokens` is part of
    `output_tokens`, and counts only the calls where the API reported it.
    `input_tokens` excludes tokens read from or written to the cache.
    """

    calls: int
    outcomes: dict[str, int]
    proposed_actions: int
    rejected_actions: int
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
    def rejected_action_rate(self) -> float | None:
        """Rejected actions per proposed action; None if none were proposed."""
        return self.rejected_actions / self.proposed_actions if self.proposed_actions else None

    @property
    def invalid_action_rate(self) -> float | None:
        """(Unusable replies + rejected actions) / (unusable replies + proposed actions).

        None if the LLM seats neither proposed an action nor sent an
        unusable reply.
        """
        attempts = self.unusable_replies + self.proposed_actions
        if not attempts:
            return None
        return (self.unusable_replies + self.rejected_actions) / attempts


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
        proposed_actions=len(actions),
        rejected_actions=sum(1 for e in actions if e["kind"] == "reject"),
        input_tokens=sum(e["input_tokens"] for e in calls),
        output_tokens=sum(e["output_tokens"] for e in calls),
        thinking_tokens=sum(e["thinking_tokens"] or 0 for e in calls),
        cache_read_tokens=sum(e["cache_read_tokens"] for e in calls),
        cache_write_tokens=sum(e["cache_write_tokens"] for e in calls),
        cost_usd=sum(e["cost_usd"] for e in calls),
        latency_s=sum(e["latency_s"] for e in calls),
    )
