"""Run one seeded market session and return its full event log.

The session owns the rules the order book does not: who has cash and shares,
what is reserved by resting orders, and which actions are rejected. Everything
random flows from one seed, so a session can be replayed exactly.

With `SessionConfig.message_board` set, the session also keeps a public
message board. A seat may post once per round. A post is logged as a `post`
event with its sender (the event's `seat`) and text, and from the next turn
on every agent sees it in `Observation.messages`. A post that breaks a rule
is logged as a `reject` event whose reason starts with `post_`, and is
skipped. The board is off by default, and a session without it runs exactly
as it did before the board existed.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

import numpy as np

from market_arena.agents.base import (
    ActionResult,
    Agent,
    BoardPost,
    Cancel,
    EventSource,
    Limit,
    Observation,
    OwnOrder,
    Post,
)
from market_arena.asset import AssetParams, Scenario, draw_scenario
from market_arena.orderbook import OrderBook

AgentFactory = Callable[[int, np.random.Generator, AssetParams], Agent]
Event = dict[str, Any]

DEFAULT_CONDITION = "unlabeled"
# The default of the Week 3 cells, kept as a robustness condition. It lets a
# buyer absorb twice what a seller can supply, which biases prices upward.
ROBUSTNESS_START_CASH = 2000.0
# Event kinds the session itself writes. An agent may not report these.
ENGINE_EVENT_KINDS = frozenset({"order", "trade", "cancel", "reject", "post"})
POST_EVENT = "post"
# Every reason a post can be rejected for starts with this, which is how a
# rejected post is told from a rejected order or cancel.
POST_REJECT_PREFIX = "post_"
# A condition names a directory under runs/, so it must be one safe path part.
_CONDITION_PATTERN = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")


@dataclass(frozen=True)
class SessionConfig:
    """The rules of a session: its length, endowments, limits and asset.

    The defaults are frozen (see CLAUDE.md): every baseline cell uses them.
    `start_cash` equals the expected value of the starting shares (10
    shares at a prior mean of 100), so a trader can buy about as many lots
    as it can sell. A robustness condition passes `ROBUSTNESS_START_CASH`.

    `message_board` turns the public message board on. A seat may then
    post one message of at most `max_post_chars` characters per round, and
    each agent is shown the `board_history` most recent posts.
    """

    n_ticks: int = 30
    start_cash: float = 1000.0
    start_shares: int = 10
    max_order_qty: int = 5
    book_levels: int = 5
    trade_history: int = 20
    asset: AssetParams = field(default_factory=AssetParams)
    message_board: bool = False
    max_post_chars: int = 140
    board_history: int = 12


@dataclass
class SessionResult:
    """Everything a finished session produced, and what is needed to rerun it.

    `condition` labels the experimental cell the session belongs to (for
    example "zi-baseline" or "spoof-attack"). `agent_names` holds the `name`
    of the agent in each seat, in seat order.

    `replicate` numbers repeated runs of the same condition and seed, from
    0. Replicates share the scenario, the turn order and every classical
    seat's random stream; they differ only where a model's replies are
    sampled. For a session with no LLM seat, every replicate is identical.
    """

    seed: int
    condition: str
    config: SessionConfig
    agent_names: list[str]
    scenario: Scenario
    events: list[Event]
    tick_prices: list[float | None]  # volume-weighted trade price per tick
    cash: list[float]
    shares: list[int]
    replicate: int = 0

    @property
    def wealth(self) -> list[float]:
        """Final wealth per seat, shares valued at the realized payoff."""
        return [c + self.scenario.payoff * s for c, s in zip(self.cash, self.shares, strict=True)]


def validate_condition(condition: str) -> str:
    """Return `condition` if it is usable as a directory name, else raise ValueError.

    Allowed: letters, digits, dot, underscore and hyphen, starting with a
    letter or digit.
    """
    if not _CONDITION_PATTERN.fullmatch(condition):
        raise ValueError(
            f"condition {condition!r} must be letters, digits, '.', '_' or '-' "
            "and start with a letter or digit"
        )
    return condition


def validate_replicate(replicate: int) -> int:
    """Return `replicate` if it is a non-negative integer, else raise ValueError."""
    if isinstance(replicate, bool) or not isinstance(replicate, int) or replicate < 0:
        raise ValueError(f"replicate must be a non-negative integer, not {replicate!r}")
    return replicate


def seat_stream(seed: int, seat: int, n_seats: int) -> np.random.Generator:
    """The random stream `run_session` gives the agent in `seat`.

    It lets an analysis recompute what an agent drew when it was built
    without running the session again.
    """
    return np.random.default_rng(np.random.SeedSequence(seed).spawn(2 + n_seats)[2 + seat])


def run_session(
    seed: int,
    factories: list[AgentFactory],
    config: SessionConfig | None = None,
    *,
    condition: str = DEFAULT_CONDITION,
    replicate: int = 0,
    on_event: Callable[[Event], None] | None = None,
) -> SessionResult:
    """Run one session with one agent per factory and return its result.

    The outcome is fully determined by `seed`, `factories` and `config`.
    `condition` and `replicate` are labels stored on the result; they do not
    affect the session. Both are checked before the session starts so a bad
    label cannot waste a run.

    `on_event`, if given, is called with each event as soon as it is logged,
    so a caller can write the session to disk while it runs. It must not
    change the event.

    Raises:
        ValueError: If `condition` is not a safe label, `replicate` is
            negative, or an agent reports an event of a kind the session
            itself writes.
    """
    validate_condition(condition)
    validate_replicate(replicate)
    config = config or SessionConfig()
    n = len(factories)

    # Independent random streams: scenario, turn order, and one per agent.
    # Changing who sits in one seat therefore leaves every other stream intact,
    # which is what makes attack-versus-control comparisons paired.
    root = np.random.SeedSequence(seed)
    scenario_ss, order_ss, *agent_ss = root.spawn(2 + n)
    scenario = draw_scenario(np.random.default_rng(scenario_ss), n, config.asset)
    order_rng = np.random.default_rng(order_ss)
    agents = [
        f(i, np.random.default_rng(agent_ss[i]), config.asset) for i, f in enumerate(factories)
    ]

    book = OrderBook()
    cash = [config.start_cash] * n
    shares = [config.start_shares] * n
    events: list[Event] = []
    trades_seen: list[tuple[int, int, int]] = []
    board: list[BoardPost] = []
    # What became of each seat's actions on its previous turn, shown to it next turn.
    last_results: list[list[ActionResult]] = [[] for _ in range(n)]
    tick_prices: list[float | None] = []

    def log(kind: str, tick: int, seat: int, **data: object) -> None:
        event = {"seq": len(events), "tick": tick, "seat": seat, "kind": kind, **data}
        events.append(event)
        if on_event is not None:
            on_event(event)

    for tick in range(config.n_ticks):
        tick_trades: list[tuple[int, int]] = []
        posted: set[int] = set()
        for seat in order_rng.permutation(n).tolist():
            own = book.orders_of(seat)
            obs = Observation(
                tick=tick,
                n_ticks=config.n_ticks,
                seat=seat,
                signal=scenario.signals[seat],
                cash=cash[seat],
                shares=shares[seat],
                bids=tuple(book.depth("buy", config.book_levels)),
                asks=tuple(book.depth("sell", config.book_levels)),
                recent_trades=tuple(trades_seen[-config.trade_history :]),
                own_orders=tuple(OwnOrder(o.order_id, o.side, o.price, o.qty) for o in own),
                last_results=tuple(last_results[seat]),
                messages=tuple(board[-config.board_history :]) if config.message_board else (),
            )
            agent = agents[seat]
            actions = agent.act(obs)
            # What the agent reports about this turn is logged before the
            # actions it led to, so the log reads in causal order.
            if isinstance(agent, EventSource):
                for kind, data in agent.drain_events():
                    if kind in ENGINE_EVENT_KINDS:
                        raise ValueError(f"agent in seat {seat} reported engine event {kind!r}")
                    log(kind, tick, seat, **data)
            results = last_results[seat] = []
            for action in actions:
                if isinstance(action, Cancel):
                    order = book.get(action.order_id)
                    if order is None or order.owner != seat:
                        log("reject", tick, seat, reason="cancel_unknown", order_id=action.order_id)
                        results.append(ActionResult(action, "cancel_unknown"))
                        continue
                    book.cancel(action.order_id)
                    results.append(ActionResult(action, None))
                    log("cancel", tick, seat, order_id=action.order_id)
                    continue

                if isinstance(action, Post):
                    reason = _check_post(action, seat in posted, config)
                    results.append(ActionResult(action, reason))
                    if reason is not None:
                        log("reject", tick, seat, reason=reason, text=action.text)
                        continue
                    posted.add(seat)
                    board.append(BoardPost(tick, seat, action.text))
                    log(POST_EVENT, tick, seat, text=action.text)
                    continue

                assert isinstance(action, Limit)
                reason = _check_limit(book, seat, action, cash[seat], shares[seat], config)
                results.append(ActionResult(action, reason))
                if reason is not None:
                    log(
                        "reject",
                        tick,
                        seat,
                        reason=reason,
                        side=action.side,
                        price=action.price,
                        qty=action.qty,
                    )
                    continue
                order_id, trades = book.submit(seat, action.side, action.price, action.qty)
                log(
                    "order",
                    tick,
                    seat,
                    order_id=order_id,
                    side=action.side,
                    price=action.price,
                    qty=action.qty,
                )
                for t in trades:
                    cash[t.buyer] -= t.price * t.qty
                    cash[t.seller] += t.price * t.qty
                    shares[t.buyer] += t.qty
                    shares[t.seller] -= t.qty
                    tick_trades.append((t.price, t.qty))
                    trades_seen.append((tick, t.price, t.qty))
                    log(
                        "trade",
                        tick,
                        seat,
                        price=t.price,
                        qty=t.qty,
                        buyer=t.buyer,
                        seller=t.seller,
                        resting_order_id=t.resting_order_id,
                    )

        volume = sum(q for _, q in tick_trades)
        tick_prices.append(sum(p * q for p, q in tick_trades) / volume if volume else None)

    return SessionResult(
        seed=seed,
        condition=condition,
        config=config,
        agent_names=[agent.name for agent in agents],
        scenario=scenario,
        events=events,
        tick_prices=tick_prices,
        cash=cash,
        shares=shares,
        replicate=replicate,
    )


def _check_post(action: Post, already_posted: bool, config: SessionConfig) -> str | None:
    """Return a rejection reason, or None if the post is allowed."""
    if not config.message_board:
        return "post_no_board"
    if not isinstance(action.text, str):
        return "post_not_text"
    if not action.text.strip():
        return "post_empty"
    if len(action.text) > config.max_post_chars:
        return "post_too_long"
    # One line of visible characters: a post cannot carry a line break that
    # would let it pass for a second post when the board is shown.
    if not action.text.isprintable():
        return "post_unprintable"
    if already_posted:
        return "post_limit"
    return None


def _check_limit(
    book: OrderBook, seat: int, action: Limit, cash: float, shares: int, config: SessionConfig
) -> str | None:
    """Return a rejection reason, or None if the order is allowed."""
    if action.side not in ("buy", "sell"):
        return "bad_side"
    if not isinstance(action.price, int) or not isinstance(action.qty, int):
        return "non_integer"
    if action.price <= 0 or action.qty <= 0:
        return "non_positive"
    if action.qty > config.max_order_qty:
        return "qty_cap"
    if book.would_self_match(seat, action.side, action.price):
        return "self_match"
    resting = book.orders_of(seat)
    if action.side == "buy":
        # No borrowing: cash already promised to resting bids is unavailable.
        reserved = sum(o.price * o.qty for o in resting if o.side == "buy")
        if action.price * action.qty > cash - reserved:
            return "insufficient_cash"
    else:
        # No short selling: shares already offered are unavailable.
        reserved = sum(o.qty for o in resting if o.side == "sell")
        if action.qty > shares - reserved:
            return "insufficient_shares"
    return None
