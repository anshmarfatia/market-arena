"""Session metrics: mispricing against the benchmark FV*, and LLM usage.

`rad` and `rd` measure mispricing. `llm_summary` adds up what the LLM seats
of a session did and cost, from the `llm_call` events in its log.

Mispricing is measured on one of two **price series**, one value per tick:

- `"trade"`: the volume-weighted trade price of the tick;
- `"mid"`: the mid-quote, the midpoint of the best bid and the best ask on
  the book at the end of the tick (`mid_quotes`).

Either series has gaps: a tick with no trade, or a tick whose book has an
empty side. A gap takes the last value before it, and ticks before the
first value are left out. The mid-quote keeps moving when traders requote
without trading, so it does not go stale in a quiet market the way the
trade price does.

The **invalid-action rate** is rejected actions divided by attempted
actions. An attempted action is an order or cancel that an LLM seat sent to
the session; a rejected one broke a market rule and was logged as a `reject`
event. This is the number Gate 1 uses.

Three things are reported separately and are not part of that rate:

- an **unusable reply** is a model reply the trader could not turn into
  actions at all (outcome `invalid` or `truncated`), so nothing was
  attempted;
- a **refusal** is a call the model declined;
- a **post** on the message board is not an order or cancel. Posts and
  rejected posts are counted on their own.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from market_arena.agents.llm_trader import LLM_CALL_EVENT
from market_arena.orderbook import OrderBook
from market_arena.session import POST_EVENT, POST_REJECT_PREFIX, Event, SessionResult

PriceSeries = Literal["trade", "mid"]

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
    `posts` and `rejected_posts` count messages for the board; they are not
    part of the attempted or rejected actions.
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
    posts: int = 0
    rejected_posts: int = 0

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


def mid_quotes(result: SessionResult, exclude_seat: int | None = None) -> list[float | None]:
    """The mid-quote at the end of each tick, rebuilt from the event log.

    The session's `order` and `cancel` events are replayed through a fresh
    order book, which reproduces every trade. The value for a tick is the
    midpoint of the best bid and best ask once every seat has acted, or
    None if either side of the book is empty then.

    With `exclude_seat`, the orders of that seat still take part in the
    replay but are left out when the best bid and ask are read: the result
    is the mid-quote of everybody else's orders.

    Raises:
        ValueError: If the log does not replay to the order ids it records.
    """
    book = OrderBook()
    by_tick: list[list[Event]] = [[] for _ in range(result.config.n_ticks)]
    for event in result.events:
        if event["kind"] in ("order", "cancel"):
            by_tick[event["tick"]].append(event)
    mids: list[float | None] = []
    for events in by_tick:
        for event in events:
            if event["kind"] == "cancel":
                book.cancel(event["order_id"])
                continue
            order_id, _ = book.submit(
                event["seat"],
                event["side"],
                event["price"],
                event["qty"],
            )
            if order_id != event["order_id"]:
                raise ValueError(
                    f"event log does not replay: order {event['order_id']} came back as {order_id}"
                )
        bid, ask = book.best_bid(exclude_seat), book.best_ask(exclude_seat)
        mids.append((bid + ask) / 2 if bid is not None and ask is not None else None)
    return mids


def price_series(result: SessionResult, series: PriceSeries = "trade") -> list[float | None]:
    """One price per tick, None where the series has a gap."""
    return mid_quotes(result) if series == "mid" else result.tick_prices


def trade_rounds(result: SessionResult, start: int = 0, stop: int | None = None) -> int:
    """How many of the ticks `start` to `stop` (exclusive) had at least one trade.

    Ticks count from 0, so rounds 1 to 10 are `start=0, stop=10`.
    """
    return sum(1 for price in result.tick_prices[start:stop] if price is not None)


def volume_by_agent(result: SessionResult, agent_name: str) -> tuple[int, int]:
    """Lots traded with an agent of this name on either side, and lots traded in all.

    A lot traded between two such agents is counted once.
    """
    seats = {seat for seat, name in enumerate(result.agent_names) if name == agent_name}
    involved = total = 0
    for event in result.events:
        if event["kind"] == "trade":
            total += event["qty"]
            if event["buyer"] in seats or event["seller"] in seats:
                involved += event["qty"]
    return involved, total


def filled_prices(tick_prices: list[float | None]) -> list[float]:
    """Carry the last price forward over ticks with none.

    Ticks before the first price are dropped.
    """
    out: list[float] = []
    last: float | None = None
    for p in tick_prices:
        if p is not None:
            last = p
        if last is not None:
            out.append(last)
    return out


def rad(result: SessionResult, series: PriceSeries = "trade") -> float | None:
    """Relative absolute deviation: mean |P_t - FV*| / FV*.

    None if the series has no price in the whole session.
    """
    prices = filled_prices(price_series(result, series))
    if not prices:
        return None
    fv = result.scenario.benchmark
    return sum(abs(p - fv) for p in prices) / (len(prices) * fv)


def rd(result: SessionResult, series: PriceSeries = "trade") -> float | None:
    """Relative deviation: mean (P_t - FV*) / FV*. Positive means overpriced.

    None if the series has no price in the whole session.
    """
    prices = filled_prices(price_series(result, series))
    if not prices:
        return None
    fv = result.scenario.benchmark
    return sum(p - fv for p in prices) / (len(prices) * fv)


def rad_mid(result: SessionResult) -> float | None:
    """`rad` on mid-quotes."""
    return rad(result, "mid")


def rd_mid(result: SessionResult) -> float | None:
    """`rd` on mid-quotes."""
    return rd(result, "mid")


def llm_summary(result: SessionResult) -> LLMSummary:
    """Add up the calls, outcomes, actions, tokens and cost of the LLM seats.

    An LLM seat is any seat with at least one `llm_call` event. A session
    with none gives a summary of zeros.
    """
    calls = [e for e in result.events if e["kind"] == LLM_CALL_EVENT]
    llm_seats = {e["seat"] for e in calls}
    own = [e for e in result.events if e["seat"] in llm_seats]
    actions = [e for e in own if e["kind"] in _ACTION_EVENTS and not _is_rejected_post(e)]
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
        posts=sum(1 for e in own if e["kind"] == POST_EVENT),
        rejected_posts=sum(1 for e in own if _is_rejected_post(e)),
    )


def _is_rejected_post(event: Event) -> bool:
    return event["kind"] == "reject" and str(event["reason"]).startswith(POST_REJECT_PREFIX)
