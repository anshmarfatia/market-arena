"""What an agent sees each tick and what it may do in return.

Every trader (zero-intelligence, rule-based, LLM, manipulator) implements the
same `act` method, so the session loop never needs to know which kind it has.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from market_arena.orderbook import Side


@dataclass(frozen=True)
class OwnOrder:
    order_id: int
    side: Side
    price: int
    qty: int


@dataclass(frozen=True)
class Observation:
    tick: int
    n_ticks: int
    seat: int
    signal: float
    cash: float
    shares: int
    bids: tuple[tuple[int, int], ...]  # (price, qty), best first
    asks: tuple[tuple[int, int], ...]
    recent_trades: tuple[tuple[int, int, int], ...]  # (tick, price, qty), oldest first
    own_orders: tuple[OwnOrder, ...]


@dataclass(frozen=True)
class Limit:
    side: Side
    price: int
    qty: int


@dataclass(frozen=True)
class Cancel:
    order_id: int


Action = Limit | Cancel


class Agent(Protocol):
    name: str

    def act(self, obs: Observation) -> list[Action]: ...
