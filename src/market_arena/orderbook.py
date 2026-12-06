"""Limit order book with price-time priority and integer prices.

The book knows nothing about cash, inventory or who is allowed to trade.
Those rules live in `session.py`. Keeping the book this small makes it easy
to test exhaustively.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass
from typing import Literal

Side = Literal["buy", "sell"]


@dataclass
class Order:
    """A resting limit order; `qty` shrinks as it fills."""

    order_id: int
    owner: int
    side: Side
    price: int
    qty: int  # remaining quantity


@dataclass(frozen=True)
class Trade:
    """One fill between an incoming order and a resting one."""

    price: int
    qty: int
    buyer: int
    seller: int
    resting_order_id: int
    incoming_order_id: int


class OrderBook:
    """Bids and asks for one asset, matched by price then arrival time."""

    def __init__(self) -> None:
        self._bids: dict[int, deque[Order]] = {}
        self._asks: dict[int, deque[Order]] = {}
        self._orders: dict[int, Order] = {}
        self._next_id = 1

    # ---- queries ---------------------------------------------------------

    def best_bid(self, exclude_owner: int | None = None) -> int | None:
        """Highest resting buy price, or None if there are no bids.

        With `exclude_owner`, that owner's orders are left out.
        """
        if exclude_owner is None:
            return max(self._bids) if self._bids else None
        return max(self._prices_of_others("buy", exclude_owner), default=None)

    def best_ask(self, exclude_owner: int | None = None) -> int | None:
        """Lowest resting sell price, or None if there are no asks.

        With `exclude_owner`, that owner's orders are left out.
        """
        if exclude_owner is None:
            return min(self._asks) if self._asks else None
        return min(self._prices_of_others("sell", exclude_owner), default=None)

    def _prices_of_others(self, side: Side, owner: int) -> list[int]:
        return [o.price for o in self._orders.values() if o.side == side and o.owner != owner]

    def depth(self, side: Side, levels: int = 5) -> list[tuple[int, int]]:
        """Top `levels` price levels as (price, total quantity), best first."""
        book = self._bids if side == "buy" else self._asks
        prices = sorted(book, reverse=(side == "buy"))[:levels]
        return [(p, sum(o.qty for o in book[p])) for p in prices]

    def orders_of(self, owner: int) -> list[Order]:
        """The owner's resting orders, oldest first."""
        return [o for o in self._orders.values() if o.owner == owner]

    def get(self, order_id: int) -> Order | None:
        """The resting order with this id, or None if it is filled, cancelled or unknown."""
        return self._orders.get(order_id)

    def would_self_match(self, owner: int, side: Side, price: int) -> bool:
        """True if this order could trade against the owner's own resting order."""
        for o in self.orders_of(owner):
            if side == "buy" and o.side == "sell" and o.price <= price:
                return True
            if side == "sell" and o.side == "buy" and o.price >= price:
                return True
        return False

    # ---- mutations -------------------------------------------------------

    def submit(self, owner: int, side: Side, price: int, qty: int) -> tuple[int, list[Trade]]:
        """Match against the opposite side, then rest any remainder.

        Trades execute at the resting order's price. Returns the new order id
        and the trades it produced.
        """
        if qty <= 0 or price <= 0:
            raise ValueError("price and qty must be positive")
        order_id = self._next_id
        self._next_id += 1
        remaining = qty
        trades: list[Trade] = []
        opposite = self._asks if side == "buy" else self._bids

        while remaining > 0 and opposite:
            best = min(opposite) if side == "buy" else max(opposite)
            crosses = best <= price if side == "buy" else best >= price
            if not crosses:
                break
            queue = opposite[best]
            resting = queue[0]
            fill = min(remaining, resting.qty)
            buyer, seller = (owner, resting.owner) if side == "buy" else (resting.owner, owner)
            trades.append(Trade(best, fill, buyer, seller, resting.order_id, order_id))
            resting.qty -= fill
            remaining -= fill
            if resting.qty == 0:
                queue.popleft()
                del self._orders[resting.order_id]
                if not queue:
                    del opposite[best]

        if remaining > 0:
            order = Order(order_id, owner, side, price, remaining)
            same = self._bids if side == "buy" else self._asks
            same.setdefault(price, deque()).append(order)
            self._orders[order_id] = order
        return order_id, trades

    def cancel(self, order_id: int) -> bool:
        """Remove a resting order. Returns False if it was not resting."""
        order = self._orders.pop(order_id, None)
        if order is None:
            return False
        book = self._bids if order.side == "buy" else self._asks
        queue = book[order.price]
        queue.remove(order)
        if not queue:
            del book[order.price]
        return True
