"""What an agent sees each tick and what it may do in return.

Every trader (zero-intelligence, rule-based, LLM, manipulator) implements the
same `act` method, so the session loop never needs to know which kind it has.

An agent that has something to record about its own turn (an LLM trader's
prompt, reply and token counts) also implements `EventSource`. The session
collects those events after each `act` call and writes them to its log.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Protocol, runtime_checkable

from market_arena.orderbook import Side


@dataclass(frozen=True)
class OwnOrder:
    """One of the agent's own resting orders, as shown to that agent."""

    order_id: int
    side: Side
    price: int
    qty: int


@dataclass(frozen=True)
class ActionResult:
    """What the session did with one action an agent returned.

    `reason` is None if the action was accepted, otherwise the same reason
    code the session logs in its `reject` event (for example
    `insufficient_cash`).
    """

    action: Action
    reason: str | None

    @property
    def accepted(self) -> bool:
        """True if the session carried the action out."""
        return self.reason is None


@dataclass(frozen=True)
class Observation:
    """Everything an agent is allowed to know when it acts.

    `last_results` holds one entry per action the agent returned on its
    previous turn, in order; it is empty on the first turn and after a turn
    with no actions.
    """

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
    last_results: tuple[ActionResult, ...] = ()


@dataclass(frozen=True)
class Limit:
    """Place a limit order."""

    side: Side
    price: int
    qty: int


@dataclass(frozen=True)
class Cancel:
    """Cancel one of the agent's own resting orders."""

    order_id: int


Action = Limit | Cancel


def best_of_others(
    levels: Sequence[tuple[int, int]], own_orders: Sequence[OwnOrder], side: Side
) -> int | None:
    """The best visible price on `side` that holds another trader's order.

    `levels` is `Observation.bids` or `Observation.asks`, best first. A
    level counts if it holds more than the agent's own orders at that
    price. Returns None if no visible level does.
    """
    for price, qty in levels:
        own = sum(o.qty for o in own_orders if o.side == side and o.price == price)
        if qty > own:
            return price
    return None


# An event an agent reports about its own turn: (kind, JSON-serializable data).
AgentEvent = tuple[str, dict[str, Any]]


class Agent(Protocol):
    """The interface every trader implements."""

    name: str

    def act(self, obs: Observation) -> list[Action]:
        """Return this tick's actions, applied in order."""
        ...


@runtime_checkable
class EventSource(Protocol):
    """An agent that reports events about its own turns for the session log."""

    def drain_events(self) -> list[AgentEvent]:
        """Return the events recorded since the last call, and forget them."""
        ...
