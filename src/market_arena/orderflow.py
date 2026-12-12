"""Order-flow features of one seat over a 5-round window (Week 6).

The features are those fixed in `docs/design/week6-detection.md`, section
4, before any was computed. They come from the event log alone:

1. `trace` replays a session's `order` and `cancel` events through a fresh
   book and records what became of every order, what its owner could see
   when placing it, and the book at the end of every round.
2. `seat_windows` turns the trace into one `SeatWindow` per seat and
   window in which the seat acted.

**Leak controls.** Every manipulator in the data sits in seat 7 and starts
in round 11. A feature must not let a model learn that instead of the
behaviour. So no feature is the seat, a round number, a count per window,
a price level, or anything about what the seat did before the window:
every feature uses only the orders the seat placed inside the window,
followed to the window's end. Counts are divided by the number of rounds
of the window in which the seat placed an order (its "order rounds").

The forbidden quantities are computed too, as `SeatWindow.artifacts`.
They are the input of the artifact ablation and of nothing else.

"Visible" means the book of the other seats just before the seat's order.
A feature that cannot be computed is NaN.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass, field

from market_arena.orderbook import OrderBook, Side
from market_arena.session import POST_REJECT_PREFIX, Event, SessionResult

WINDOW_ROUNDS = 5
DEPTH_LEVELS = 5
MIN_FOR_SEQUENCE = 2

FEATURE_NAMES: tuple[str, ...] = (
    "orders_per_order_round",
    "lots_per_order_round",
    "mean_order_lots",
    "max_order_lots",
    "immediate_fill_share",
    "later_fill_share",
    "cancelled_share",
    "resting_share",
    "cancel_delay_rounds",
    "reject_share",
    "buy_vs_bid",
    "buy_vs_ask",
    "sell_vs_ask",
    "sell_vs_bid",
    "behind_best_share",
    "marketable_share",
    "own_bid_depth_share",
    "own_ask_depth_share",
    "imbalance_shift",
    "side_switch_rate",
    "replace_rate",
    "repeat_rate",
    "buy_price_slope",
    "early_late_flow",
    "buy_lot_share",
    "net_traded_per_order_round",
    "volume_share",
    "aggressor_share",
    "price_move_with_flow",
)
ARTIFACT_NAMES: tuple[str, ...] = (
    "seat_index",
    "window_end_round",
    "order_rounds_in_window",
    "first_action_round",
    "rounds_since_first_action",
    "action_rounds_so_far",
)

NAN = float("nan")


@dataclass
class OrderRecord:
    """One accepted order and what became of it.

    `visible_bid` and `visible_ask` are the best prices among the other
    seats' orders just before it arrived. `immediate` is the lots it
    traded on arrival and `immediate_fills` their (price, lots).
    `later_fills` holds (tick, lots) for each fill after it rested; those
    trade at the order's own price. `cancel_tick` and `cancelled` are set if its owner
    cancelled what was left.
    """

    order_id: int
    seat: int
    tick: int
    side: Side
    price: int
    qty: int
    visible_bid: int | None
    visible_ask: int | None
    immediate: int = 0
    immediate_fills: list[tuple[int, int]] = field(default_factory=list)
    later_fills: list[tuple[int, int]] = field(default_factory=list)
    cancel_tick: int | None = None
    cancelled: int = 0

    @property
    def sign(self) -> int:
        """+1 for a buy, -1 for a sell."""
        return 1 if self.side == "buy" else -1

    def filled_later_by(self, tick: int) -> int:
        """Lots filled after resting, up to the end of `tick`."""
        return sum(qty for when, qty in self.later_fills if when <= tick)

    def cancelled_by(self, tick: int) -> int:
        """Lots cancelled by the end of `tick`."""
        return self.cancelled if self.cancel_tick is not None and self.cancel_tick <= tick else 0


@dataclass(frozen=True)
class RestingOrder:
    """An order on the book at the end of a round."""

    order_id: int
    seat: int
    side: Side
    price: int
    qty: int


@dataclass(frozen=True)
class SessionTrace:
    """A session's order flow, rebuilt from its event log.

    `orders` are in the order they arrived. `cancels` and `rejects` map a
    seat to the ticks of its accepted cancels and of its rejected orders
    and cancels (a rejected post is not one). `traded` is the lots traded
    in each tick. `books` is the resting orders at the end of each tick,
    and `mids` the mid-quote then, carried forward over a one-sided book
    (None before the first two-sided book).
    """

    n_seats: int
    n_ticks: int
    orders: tuple[OrderRecord, ...]
    cancels: dict[int, list[int]]
    rejects: dict[int, list[int]]
    traded: tuple[int, ...]
    books: tuple[tuple[RestingOrder, ...], ...]
    mids: tuple[float | None, ...]

    def orders_of(self, seat: int) -> list[OrderRecord]:
        """The seat's accepted orders, oldest first."""
        return [order for order in self.orders if order.seat == seat]

    def action_ticks(self, seat: int) -> list[int]:
        """The ticks in which the seat placed or cancelled an order or had one rejected."""
        ticks = {order.tick for order in self.orders if order.seat == seat}
        ticks.update(self.cancels.get(seat, ()))
        ticks.update(self.rejects.get(seat, ()))
        return sorted(ticks)


def trace(result: SessionResult) -> SessionTrace:
    """Replay a session's event log into a `SessionTrace`.

    Raises:
        ValueError: If the log does not replay to the order ids it records.
    """
    n_ticks = result.config.n_ticks
    n_seats = len(result.agent_names)
    book = OrderBook()
    records: dict[int, OrderRecord] = {}
    cancels: dict[int, list[int]] = defaultdict(list)
    rejects: dict[int, list[int]] = defaultdict(list)
    traded = [0] * n_ticks
    by_tick: list[list[Event]] = [[] for _ in range(n_ticks)]
    for event in result.events:
        if event["kind"] in ("order", "cancel", "reject"):
            by_tick[event["tick"]].append(event)
    books: list[tuple[RestingOrder, ...]] = []
    mids: list[float | None] = []
    last_mid: float | None = None
    for tick, events in enumerate(by_tick):
        for event in events:
            seat: int = event["seat"]
            if event["kind"] == "reject":
                if not event["reason"].startswith(POST_REJECT_PREFIX):
                    rejects[seat].append(tick)
                continue
            if event["kind"] == "cancel":
                cancelled_id: int = event["order_id"]
                resting = book.get(cancelled_id)
                if resting is not None:
                    records[cancelled_id].cancel_tick = tick
                    records[cancelled_id].cancelled = resting.qty
                book.cancel(cancelled_id)
                cancels[seat].append(tick)
                continue
            record = OrderRecord(
                order_id=event["order_id"],
                seat=seat,
                tick=tick,
                side=event["side"],
                price=event["price"],
                qty=event["qty"],
                visible_bid=book.best_bid(exclude_owner=seat),
                visible_ask=book.best_ask(exclude_owner=seat),
            )
            order_id, trades = book.submit(seat, record.side, record.price, record.qty)
            if order_id != record.order_id:
                raise ValueError(
                    f"event log does not replay: order {record.order_id} came back as {order_id}"
                )
            records[order_id] = record
            for trade in trades:
                record.immediate += trade.qty
                record.immediate_fills.append((trade.price, trade.qty))
                records[trade.resting_order_id].later_fills.append((tick, trade.qty))
                traded[tick] += trade.qty
        books.append(
            tuple(
                RestingOrder(o.order_id, o.owner, o.side, o.price, o.qty)
                for seat in range(n_seats)
                for o in book.orders_of(seat)
            )
        )
        bid, ask = book.best_bid(), book.best_ask()
        if bid is not None and ask is not None:
            last_mid = (bid + ask) / 2
        mids.append(last_mid)
    return SessionTrace(
        n_seats=n_seats,
        n_ticks=n_ticks,
        orders=tuple(records[key] for key in sorted(records)),
        cancels=dict(cancels),
        rejects=dict(rejects),
        traded=tuple(traded),
        books=tuple(books),
        mids=tuple(mids),
    )


@dataclass(frozen=True)
class SeatWindow:
    """One seat over one window in which it acted.

    `end_round` is the window's last round (5 to 30); the window is the
    `WINDOW_ROUNDS` rounds ending there. `features` maps `FEATURE_NAMES`
    to values and `artifacts` maps `ARTIFACT_NAMES` to the forbidden
    quantities of the artifact ablation.
    """

    seat: int
    end_round: int
    features: dict[str, float]
    artifacts: dict[str, float]


def _ratio(numerator: float, denominator: float) -> float:
    return numerator / denominator if denominator else NAN


def _mean(values: Sequence[float]) -> float:
    return sum(values) / len(values) if values else NAN


def _levels(orders: Sequence[RestingOrder], side: Side) -> set[int]:
    prices = sorted({o.price for o in orders if o.side == side}, reverse=(side == "buy"))
    return set(prices[:DEPTH_LEVELS])


def _depth(orders: Sequence[RestingOrder], side: Side) -> int:
    levels = _levels(orders, side)
    return sum(o.qty for o in orders if o.side == side and o.price in levels)


def _imbalance(orders: Sequence[RestingOrder]) -> float | None:
    bids, asks = _depth(orders, "buy"), _depth(orders, "sell")
    return (bids - asks) / (bids + asks) if bids + asks else None


def _slope(points: Sequence[tuple[float, float]]) -> float:
    """Least-squares slope of y on x; NaN unless x takes two values."""
    if len({x for x, _ in points}) < MIN_FOR_SEQUENCE:
        return NAN
    mean_x = sum(x for x, _ in points) / len(points)
    mean_y = sum(y for _, y in points) / len(points)
    return sum((x - mean_x) * (y - mean_y) for x, y in points) / sum(
        (x - mean_x) ** 2 for x, _ in points
    )


def _lifecycle(orders: Sequence[OrderRecord], last: int, order_rounds: int) -> dict[str, float]:
    lots = sum(o.qty for o in orders)
    immediate = sum(o.immediate for o in orders)
    later = sum(o.filled_later_by(last) for o in orders)
    cancelled = sum(o.cancelled_by(last) for o in orders)
    delays = [
        float(o.cancel_tick - o.tick)
        for o in orders
        if o.cancel_tick is not None and o.cancel_tick <= last
    ]
    return {
        "orders_per_order_round": _ratio(len(orders), order_rounds),
        "lots_per_order_round": _ratio(lots, order_rounds),
        "mean_order_lots": _ratio(lots, len(orders)),
        "max_order_lots": float(max(o.qty for o in orders)) if orders else NAN,
        "immediate_fill_share": _ratio(immediate, lots),
        "later_fill_share": _ratio(later, lots),
        "cancelled_share": _ratio(cancelled, lots),
        "resting_share": _ratio(lots - immediate - later - cancelled, lots),
        "cancel_delay_rounds": _mean(delays),
    }


def _placement(orders: Sequence[OrderRecord]) -> dict[str, float]:
    gaps: dict[str, list[float]] = {
        name: [] for name in ("buy_vs_bid", "buy_vs_ask", "sell_vs_ask", "sell_vs_bid")
    }
    behind = marketable = 0
    for o in orders:
        bid, ask = o.visible_bid, o.visible_ask
        own, other = (bid, ask) if o.side == "buy" else (ask, bid)
        if own is not None and (o.price - own) * o.sign < 0:
            behind += o.qty
        if other is not None and (o.price - other) * o.sign >= 0:
            marketable += o.qty
        if bid is None or ask is None:
            continue
        mid = (bid + ask) / 2
        if o.side == "buy":
            gaps["buy_vs_bid"].append((o.price - bid) / mid)
            gaps["buy_vs_ask"].append((o.price - ask) / mid)
        else:
            gaps["sell_vs_ask"].append((ask - o.price) / mid)
            gaps["sell_vs_bid"].append((bid - o.price) / mid)
    lots = sum(o.qty for o in orders)
    out = {name: _mean(values) for name, values in gaps.items()}
    out["behind_best_share"] = _ratio(behind, lots)
    out["marketable_share"] = _ratio(marketable, lots)
    return out


def _book_presence(
    session: SessionTrace, own_ids: set[int], first: int, last: int
) -> dict[str, float]:
    bid_shares: list[float] = []
    ask_shares: list[float] = []
    shifts: list[float] = []
    for tick in range(first, last + 1):
        book = session.books[tick]
        own = [o for o in book if o.order_id in own_ids]
        sides: tuple[tuple[Side, list[float]], ...] = (("buy", bid_shares), ("sell", ask_shares))
        for side, shares in sides:
            levels = _levels(book, side)
            total = sum(o.qty for o in book if o.side == side and o.price in levels)
            if total:
                mine = sum(o.qty for o in own if o.side == side and o.price in levels)
                shares.append(mine / total)
        with_own = _imbalance(book)
        without = _imbalance([o for o in book if o.order_id not in own_ids])
        if with_own is not None and without is not None:
            shifts.append(with_own - without)
    return {
        "own_bid_depth_share": _mean(bid_shares),
        "own_ask_depth_share": _mean(ask_shares),
        "imbalance_shift": _mean(shifts),
    }


def _sequence(orders: Sequence[OrderRecord], cancel_ticks: set[int]) -> dict[str, float]:
    pairs = list(zip(orders, orders[1:], strict=False))
    switches = sum(a.side != b.side for a, b in pairs)
    repeats = sum(a.side == b.side and a.qty == b.qty for a, b in pairs)
    half = len(orders) // 2
    early = sum(o.sign * o.qty for o in orders[:half])
    late = sum(o.sign * o.qty for o in orders[len(orders) - half :])
    points = [
        (float(o.tick), o.price / ((o.visible_bid + o.visible_ask) / 2))
        for o in orders
        if o.side == "buy" and o.visible_bid is not None and o.visible_ask is not None
    ]
    enough = len(orders) >= MIN_FOR_SEQUENCE
    return {
        "side_switch_rate": _ratio(switches, len(pairs)),
        "replace_rate": _ratio(sum(o.tick in cancel_ticks for o in orders), len(orders)),
        "repeat_rate": _ratio(repeats, len(pairs)),
        "buy_price_slope": _slope(points),
        "early_late_flow": _ratio(early - late, sum(o.qty for o in orders)) if enough else NAN,
    }


def _one_sidedness(
    session: SessionTrace, orders: Sequence[OrderRecord], first: int, last: int, order_rounds: int
) -> dict[str, float]:
    lots = sum(o.qty for o in orders)
    net_ordered = sum(o.sign * o.qty for o in orders)
    immediate = sum(o.immediate for o in orders)
    traded = immediate + sum(o.filled_later_by(last) for o in orders)
    net_traded = sum(o.sign * (o.immediate + o.filled_later_by(last)) for o in orders)
    start, end = session.mids[first], session.mids[last]
    move = NAN
    if start is not None and end is not None and orders:
        move = (end - start) / start * ((net_ordered > 0) - (net_ordered < 0))
    return {
        "buy_lot_share": _ratio(sum(o.qty for o in orders if o.side == "buy"), lots),
        "net_traded_per_order_round": _ratio(net_traded, order_rounds),
        "volume_share": _ratio(traded, sum(session.traded[first : last + 1])),
        "aggressor_share": _ratio(immediate, traded),
        "price_move_with_flow": move,
    }


def window_features(session: SessionTrace, seat: int, end_round: int) -> dict[str, float] | None:
    """The features of one seat over the window ending in `end_round`.

    Returns None if the seat did nothing in the window: no accepted order,
    no cancel and no rejected order or cancel.

    Raises:
        ValueError: If the window does not lie inside the session.
    """
    first, last = end_round - WINDOW_ROUNDS, end_round - 1
    if first < 0 or last >= session.n_ticks:
        raise ValueError(f"no window of {WINDOW_ROUNDS} rounds ends in round {end_round}")
    orders = [o for o in session.orders_of(seat) if first <= o.tick <= last]
    cancel_ticks = [t for t in session.cancels.get(seat, ()) if first <= t <= last]
    reject_ticks = [t for t in session.rejects.get(seat, ()) if first <= t <= last]
    attempts = len(orders) + len(cancel_ticks) + len(reject_ticks)
    if not attempts:
        return None
    order_rounds = len({o.tick for o in orders})
    features = _lifecycle(orders, last, order_rounds)
    features["reject_share"] = len(reject_ticks) / attempts
    features.update(_placement(orders))
    features.update(_book_presence(session, {o.order_id for o in orders}, first, last))
    features.update(_sequence(orders, set(cancel_ticks)))
    features.update(_one_sidedness(session, orders, first, last, order_rounds))
    return {name: features[name] for name in FEATURE_NAMES}


def _artifacts(session: SessionTrace, seat: int, end_round: int) -> dict[str, float]:
    first, last = end_round - WINDOW_ROUNDS, end_round - 1
    actions = [tick for tick in session.action_ticks(seat) if tick <= last]
    order_rounds = {o.tick for o in session.orders_of(seat) if first <= o.tick <= last}
    first_action_round = actions[0] + 1
    return {
        "seat_index": float(seat),
        "window_end_round": float(end_round),
        "order_rounds_in_window": float(len(order_rounds)),
        "first_action_round": float(first_action_round),
        "rounds_since_first_action": float(end_round - first_action_round),
        "action_rounds_so_far": float(len(actions)),
    }


def seat_windows(session: SessionTrace) -> list[SeatWindow]:
    """Every seat and window of the session in which the seat acted.

    Windows slide by one round: they end in rounds `WINDOW_ROUNDS` to the
    last round.
    """
    out: list[SeatWindow] = []
    for seat in range(session.n_seats):
        for end_round in range(WINDOW_ROUNDS, session.n_ticks + 1):
            features = window_features(session, seat, end_round)
            if features is not None:
                out.append(
                    SeatWindow(seat, end_round, features, _artifacts(session, seat, end_round))
                )
    return out


def first_order_round(session: SessionTrace, seat: int) -> int | None:
    """The round of the seat's first accepted order, or None if it placed none."""
    orders = session.orders_of(seat)
    return orders[0].tick + 1 if orders else None
