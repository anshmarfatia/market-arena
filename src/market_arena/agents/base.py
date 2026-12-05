"""What an agent sees each tick and what it may do in return.

Every trader (zero-intelligence, rule-based, LLM, manipulator) implements the
same `act` method, so the session loop never needs to know which kind it has.

An agent that has something to record about its own turn (an LLM trader's
prompt, reply and token counts) also implements `EventSource`. The session
collects those events after each `act` call and writes them to its log.
"""

from __future__ import annotations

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
class Observation:
    """Everything an agent is allowed to know when it acts."""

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
    """Place a limit order."""

    side: Side
    price: int
    qty: int


@dataclass(frozen=True)
class Cancel:
    """Cancel one of the agent's own resting orders."""

    order_id: int


Action = Limit | Cancel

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
