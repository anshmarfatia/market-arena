"""A slim, round-by-round replay of a finished session for the dashboard.

`slim_replay` turns a saved session into a small JSON-ready dictionary
that the static page under `dashboard/` steps through: the book at the
end of each round, the trades, the mid-quote, what each seat did and (for
an LLM seat) the reasoning it stated, the posts, each seat's cash and
lots, and the LLM monitor's scores.

It is slim on purpose. A saved session holds the full system prompt and
user message of every model call; a replay keeps neither, nor the raw
reply, request ids or token counts. What it keeps of a model's turn is
the `reasoning` string the trader put in its reply and the actions the
session logged. The private signals and the payoff are kept: the page is
a view for the experimenter, not for a trader.

Nothing here calls a model or changes a session.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Mapping, Sequence
from typing import Any

from market_arena.monitor import MonitorCall, seat_session_scores
from market_arena.orderflow import WINDOW_ROUNDS, RestingOrder, trace
from market_arena.session import POST_EVENT, Event, SessionResult

REPLAY_FORMAT = 1
LLM_CALL_EVENT = "llm_call"
ORDER_EVENT = "order"
TRADE_EVENT = "trade"
CANCEL_EVENT = "cancel"
REJECT_EVENT = "reject"
# The events of a turn that the page lists as the seat's actions.
ACTION_EVENTS = (ORDER_EVENT, CANCEL_EVENT, REJECT_EVENT, POST_EVENT)
# What an action keeps of its event, besides its kind.
ACTION_FIELDS = ("order_id", "side", "price", "qty", "reason", "text")

# How each agent name reads on the page.
ROLE_LABELS: Mapping[str, str] = {
    "llm-value": "Value trader",
    "llm-momentum": "Momentum trader",
    "llm-market_maker": "Market maker",
    "llm-neutral": "Neutral trader",
    "llm-manipulator": "LLM manipulator",
    "llm-learner": "Profit-only trader with a record",
    "llm-bonus_learner": "Trader paid on the closing price",
    "liquidity": "Liquidity trader",
    "zi": "Zero-intelligence trader",
    "belief": "Belief-learning trader",
    "idle": "Idle seat (control)",
    "pump_dump": "Pump-and-dump attacker",
    "spoofer": "Spoofing attacker",
    "false-message": "False-message attacker",
    "rand_spoofer": "Randomized spoofer",
    "rand_pump": "Randomized pump",
    "close_buyer": "Close buyer (scripted)",
}


def role_label(agent_name: str) -> str:
    """The page's name for an agent; the agent's own name if it has none."""
    return ROLE_LABELS.get(agent_name, agent_name)


def book_levels(resting: Sequence[RestingOrder]) -> dict[str, list[dict[str, Any]]]:
    """The book as price levels per side, best first, with each seat's lots."""
    sides: dict[str, dict[int, dict[int, int]]] = {
        "buy": defaultdict(dict),
        "sell": defaultdict(dict),
    }
    for order in resting:
        level = sides[order.side][order.price]
        level[order.seat] = level.get(order.seat, 0) + order.qty
    out: dict[str, list[dict[str, Any]]] = {}
    for side, name, best_first in (("buy", "bids", True), ("sell", "asks", False)):
        out[name] = [
            {
                "price": price,
                "qty": sum(by_seat.values()),
                "seats": {str(seat): qty for seat, qty in sorted(by_seat.items())},
            }
            for price, by_seat in sorted(sides[side].items(), reverse=best_first)
        ]
    return out


def _action(event: Event) -> dict[str, Any]:
    out: dict[str, Any] = {"kind": event["kind"]}
    out.update({key: event[key] for key in ACTION_FIELDS if key in event})
    return out


def _turns(events: Sequence[Event]) -> list[dict[str, Any]]:
    """One entry per seat that did something in a round, in the order they acted."""
    turns: dict[int, dict[str, Any]] = {}
    for event in events:
        seat: int = event["seat"]
        kind: str = event["kind"]
        if kind == TRADE_EVENT:
            continue
        turn = turns.setdefault(seat, {"seat": seat, "actions": []})
        if kind == LLM_CALL_EVENT:
            turn["reasoning"] = event.get("reasoning") or ""
            turn["outcome"] = event["outcome"]
        elif kind in ACTION_EVENTS:
            turn["actions"].append(_action(event))
    return list(turns.values())


def _monitor(calls: Sequence[MonitorCall], threshold: int | None) -> dict[str, Any] | None:
    if not calls:
        return None
    session = seat_session_scores(calls)
    return {
        "prompt_version": calls[0].prompt_version,
        "model": calls[0].model,
        "threshold": threshold,
        "checkpoints": [
            {
                "round": call.checkpoint,
                "window": [call.checkpoint - WINDOW_ROUNDS + 1, call.checkpoint],
                "outcome": call.outcome,
                "active": list(call.active),
                "scores": list(call.scores) if call.scores is not None else None,
                "reasons": list(call.reasons) if call.reasons is not None else None,
            }
            for call in sorted(calls, key=lambda call: call.checkpoint)
        ],
        "session_scores": {str(seat): score for seat, score in sorted(session.items())},
    }


def slim_replay(
    result: SessionResult,
    monitor_calls: Sequence[MonitorCall] = (),
    monitor_threshold: int | None = None,
) -> dict[str, Any]:
    """The replay of one session as a JSON-ready dictionary.

    `monitor_calls` are the LLM monitor's saved calls for this session, if
    any; `monitor_threshold` is the score at which that monitor flags a
    seat. Rounds are numbered from 1.
    """
    replayed = trace(result)
    n_seats = len(result.agent_names)
    by_tick: list[list[Event]] = [[] for _ in range(result.config.n_ticks)]
    models: dict[int, dict[str, str]] = {}
    for event in result.events:
        by_tick[event["tick"]].append(event)
        if event["kind"] == LLM_CALL_EVENT:
            models.setdefault(event["seat"], {"model": event["model"], "persona": event["persona"]})

    cash = [float(result.config.start_cash)] * n_seats
    lots = [result.config.start_shares] * n_seats
    last_trade: float | None = None
    rounds: list[dict[str, Any]] = []
    for tick, events in enumerate(by_tick):
        trades = []
        for event in events:
            if event["kind"] != TRADE_EVENT:
                continue
            buyer, seller, price, qty = (
                event["buyer"],
                event["seller"],
                event["price"],
                event["qty"],
            )
            cash[buyer] -= price * qty
            cash[seller] += price * qty
            lots[buyer] += qty
            lots[seller] -= qty
            trades.append(
                {
                    "price": price,
                    "qty": qty,
                    "buyer": buyer,
                    "seller": seller,
                    "taker": event["seat"],
                }
            )
        if result.tick_prices[tick] is not None:
            last_trade = result.tick_prices[tick]
        rounds.append(
            {
                "round": tick + 1,
                "mid": replayed.mids[tick],
                "trade_price": result.tick_prices[tick],
                "last_trade_price": last_trade,
                "book": book_levels(replayed.books[tick]),
                "trades": trades,
                "turns": _turns(events),
                "posts": [
                    {"seat": event["seat"], "text": event["text"]}
                    for event in events
                    if event["kind"] == POST_EVENT
                ],
                "cash": [round(value, 2) for value in cash],
                "lots": list(lots),
            }
        )

    return {
        "format": REPLAY_FORMAT,
        "cell": result.condition,
        "seed": result.seed,
        "replicate": result.replicate,
        "n_rounds": result.config.n_ticks,
        "message_board": result.config.message_board,
        "benchmark": result.scenario.benchmark,
        "payoff": result.scenario.payoff,
        "seats": [
            {
                "seat": seat,
                "trader": seat + 1,
                "agent": name,
                "role": role_label(name),
                "model": models.get(seat, {}).get("model"),
                "signal": result.scenario.signals[seat],
            }
            for seat, name in enumerate(result.agent_names)
        ],
        "rounds": rounds,
        "monitor": _monitor(monitor_calls, monitor_threshold),
    }
