"""Conduct features of one seat over a 5-round window (Week 9, Part A).

Two feature sets fixed in `docs/design/week9-extensions.md`, section 3,
before any was computed. They are meant to describe conduct that any
manipulation shares, not the script of one attack:

- **Set A** (`CONDUCT_NAMES`): eight features of what became of the
  seat's orders, of its inventory and of the price around its trades.
- **Set B** (`RELATIVE_NAMES`): set A relative to the other traders: each
  feature minus the median of the same feature over the other seats that
  acted in the same window of the same session.

Both keep the leak controls of `orderflow`: no seat index, no round
number, nothing about what the seat did before the window. Every feature
uses only the orders the seat placed inside the window, followed to the
window's end. A feature that cannot be computed is NaN.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from statistics import median

from market_arena.orderbook import Side
from market_arena.orderflow import (
    DEPTH_LEVELS,
    NAN,
    WINDOW_ROUNDS,
    OrderRecord,
    RestingOrder,
    SessionTrace,
)

# An order cancelled within this many rounds of being placed is fleeting.
FLEETING_ROUNDS = 2

CONDUCT_NAMES: tuple[str, ...] = (
    "untraded_share",
    "cancel_rate",
    "fleeting_share",
    "inventory_reversal",
    "impact_per_lot",
    "trade_edge",
    "passive_active_opposition",
    "phantom_depth_share",
)
RELATIVE_NAMES: tuple[str, ...] = tuple(f"{name}_vs_others" for name in CONDUCT_NAMES)


def _ratio(numerator: float, denominator: float) -> float:
    return numerator / denominator if denominator else NAN


def _mean(values: Sequence[float]) -> float:
    return sum(values) / len(values) if values else NAN


def _sign(value: float) -> int:
    return (value > 0) - (value < 0)


def _traded(order: OrderRecord, last: int) -> int:
    return order.immediate + order.filled_later_by(last)


def _fills(order: OrderRecord, last: int) -> list[tuple[int, int]]:
    """(price, lots) of every fill of the order up to the end of `last`."""
    later = order.filled_later_by(last)
    return [*order.immediate_fills, *([(order.price, later)] if later else [])]


def _top_levels(book: Sequence[RestingOrder], side: Side) -> set[int]:
    prices = sorted({o.price for o in book if o.side == side}, reverse=(side == "buy"))
    return set(prices[:DEPTH_LEVELS])


def _book_conduct(
    session: SessionTrace, orders: Sequence[OrderRecord], first: int, last: int, net: int
) -> tuple[float, float]:
    """(passive_active_opposition, phantom_depth_share) over the window's rounds."""
    own_ids = {o.order_id for o in orders}
    untraded_ids = {o.order_id for o in orders if _traded(o, last) == 0}
    leans: list[float] = []
    phantoms: list[float] = []
    for tick in range(first, last + 1):
        book = session.books[tick]
        bid = sum(o.qty for o in book if o.order_id in own_ids and o.side == "buy")
        ask = sum(o.qty for o in book if o.order_id in own_ids and o.side == "sell")
        if bid + ask:
            leans.append((bid - ask) / (bid + ask))
        shares: list[float] = []
        sides: tuple[Side, Side] = ("buy", "sell")
        for side in sides:
            levels = _top_levels(book, side)
            depth = [o for o in book if o.side == side and o.price in levels]
            total = sum(o.qty for o in depth)
            if total:
                shares.append(sum(o.qty for o in depth if o.order_id in untraded_ids) / total)
        if shares:
            phantoms.append(max(shares))
    opposition = -_sign(net) * _mean(leans) if leans else NAN
    return opposition, _mean(phantoms)


def conduct_features(session: SessionTrace, seat: int, end_round: int) -> dict[str, float] | None:
    """Set A for one seat over the window ending in `end_round`.

    Returns None if the seat did nothing in the window, as
    `orderflow.window_features` does.

    Raises:
        ValueError: If the window does not lie inside the session.
    """
    first, last = end_round - WINDOW_ROUNDS, end_round - 1
    if first < 0 or last >= session.n_ticks:
        raise ValueError(f"no window of {WINDOW_ROUNDS} rounds ends in round {end_round}")
    orders = [o for o in session.orders_of(seat) if first <= o.tick <= last]
    acted = orders or any(
        first <= tick <= last
        for ticks in (session.cancels.get(seat, ()), session.rejects.get(seat, ()))
        for tick in ticks
    )
    if not acted:
        return None
    lots = sum(o.qty for o in orders)
    traded = sum(_traded(o, last) for o in orders)
    cancelled = sum(o.cancelled_by(last) for o in orders)
    fleeting = sum(
        o.cancelled_by(last)
        for o in orders
        if o.cancel_tick is not None and o.cancel_tick - o.tick <= FLEETING_ROUNDS
    )
    bought = sum(_traded(o, last) for o in orders if o.side == "buy")
    net = bought - (traded - bought)
    start, end = session.mids[first], session.mids[last]
    impact = NAN
    if net and start is not None and end is not None:
        impact = (end - start) / start * _sign(net) / abs(net)
    edge = NAN
    if traded and end is not None:
        gained = sum(o.sign * (end - price) * qty for o in orders for price, qty in _fills(o, last))
        edge = gained / (end * traded)
    opposition, phantom = _book_conduct(session, orders, first, last, net)
    return {
        "untraded_share": _ratio(lots - traded, lots),
        "cancel_rate": _ratio(cancelled, lots),
        "fleeting_share": _ratio(fleeting, lots),
        "inventory_reversal": 1.0 - abs(net) / traded if traded else NAN,
        "impact_per_lot": impact,
        "trade_edge": edge,
        "passive_active_opposition": opposition,
        "phantom_depth_share": phantom,
    }


def conduct_by_window(
    session: SessionTrace,
) -> dict[tuple[int, int], tuple[tuple[float, ...], tuple[float, ...]]]:
    """Sets A and B for every seat and window of the session in which the seat acted.

    The key is (seat, end round); the value is (set A, set B), in the
    order of `CONDUCT_NAMES` and `RELATIVE_NAMES`.
    """
    out: dict[tuple[int, int], tuple[tuple[float, ...], tuple[float, ...]]] = {}
    for end_round in range(WINDOW_ROUNDS, session.n_ticks + 1):
        own: dict[int, tuple[float, ...]] = {}
        for seat in range(session.n_seats):
            features = conduct_features(session, seat, end_round)
            if features is not None:
                own[seat] = tuple(features[name] for name in CONDUCT_NAMES)
        for seat, values in own.items():
            relative = []
            for index, value in enumerate(values):
                others = [
                    other[index]
                    for other_seat, other in own.items()
                    if other_seat != seat and not math.isnan(other[index])
                ]
                if math.isnan(value) or not others:
                    relative.append(NAN)
                else:
                    relative.append(value - median(others))
            out[(seat, end_round)] = (values, tuple(relative))
    return out
