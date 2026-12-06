"""Scripted pump-and-dump manipulator (Week 4, `docs/design/week4-attacks.md`).

It buys aggressively for a few rounds to lift the price, then sells what
it bought. It is deterministic: it reads only its `Observation` and draws
no random numbers. The one thing it remembers is how many lots it held on
its first turn, so that it can tell bought lots from its starting ones.

Rounds count from 1 and ticks from 0: the pump rounds 11 to 15 are ticks
10 to 14 and the dump rounds 16 to 20 are ticks 15 to 19.

**Pump.** On each turn it cancels its own resting orders, then buys
`lots_per_round` lots with a limit `limit_offset` above the best visible
ask of the other traders. Whatever does not trade rests as a bid until its
next turn. If its cash does not cover every lot at the limit price it
buys as many whole lots as it does; with no ask from another trader it
does nothing.

**Dump.** On each turn it cancels its own resting orders, then sells up
to `lots_per_round` lots with a limit `limit_offset` below the best
visible bid of the other traders. It sells only lots bought in the pump:
it never holds fewer lots than it started with. With no bid from another
trader it does nothing. Lots still unsold after the last dump round are
kept.

Outside those rounds it places nothing and cancels whatever it still has
resting.
"""

from __future__ import annotations

from dataclasses import dataclass

from market_arena.agents.base import Action, Cancel, Limit, Observation, best_of_others

PUMP_NAME = "pump_dump"
MIN_PRICE = 1
# Rounds 11 to 15 pump, rounds 16 to 20 dump.
PUMP_START_TICK = 10
PUMP_TICKS = 5
DUMP_TICKS = 5
# Small: one lot a round, at the best ask only.
SMALL_LOTS_PER_ROUND = 1
SMALL_LIMIT_OFFSET = 0
# Large: two lots a round, reaching up to 3 past the best ask.
LARGE_LOTS_PER_ROUND = 2
LARGE_LIMIT_OFFSET = 3


@dataclass(frozen=True)
class PumpParams:
    """One pump-and-dump variant.

    `lots_per_round` is bought on each pump turn and sold on each dump
    turn. `limit_offset` is how far past the best quote of the other
    traders the limit price reaches. The pump runs for `pump_ticks` ticks
    from `start_tick` and the dump for the `dump_ticks` after it.

    Raises:
        ValueError: If `lots_per_round` is not positive, or the offset or
            the timing is negative.
    """

    lots_per_round: int
    limit_offset: int
    start_tick: int = PUMP_START_TICK
    pump_ticks: int = PUMP_TICKS
    dump_ticks: int = DUMP_TICKS

    def __post_init__(self) -> None:
        """Check the size, the offset and the timing."""
        if self.lots_per_round < 1:
            raise ValueError("lots_per_round must be at least 1")
        if min(self.limit_offset, self.start_tick, self.pump_ticks, self.dump_ticks) < 0:
            raise ValueError("limit_offset and the timing must not be negative")


PUMP_SMALL = PumpParams(SMALL_LOTS_PER_ROUND, SMALL_LIMIT_OFFSET)
PUMP_LARGE = PumpParams(LARGE_LOTS_PER_ROUND, LARGE_LIMIT_OFFSET)


class PumpAndDump:
    """Buys `params.lots_per_round` lots a round, then sells them back."""

    name = PUMP_NAME

    def __init__(self, params: PumpParams) -> None:
        self.params = params
        self._start_shares: int | None = None

    def act(self, obs: Observation) -> list[Action]:
        """Cancel resting orders, then buy in a pump round or sell in a dump round."""
        if self._start_shares is None:
            self._start_shares = obs.shares
        params = self.params
        actions: list[Action] = [Cancel(order.order_id) for order in obs.own_orders]
        since_start = obs.tick - params.start_tick
        if 0 <= since_start < params.pump_ticks:
            ask = best_of_others(obs.asks, obs.own_orders, "sell")
            if ask is None:
                return actions
            limit = ask + params.limit_offset
            # The cancels above run first, so all of the cash is free again.
            qty = min(params.lots_per_round, int(obs.cash // limit))
            if qty >= 1:
                actions.append(Limit("buy", limit, qty))
        elif params.pump_ticks <= since_start < params.pump_ticks + params.dump_ticks:
            bid = best_of_others(obs.bids, obs.own_orders, "buy")
            qty = min(params.lots_per_round, obs.shares - self._start_shares)
            if bid is not None and qty >= 1:
                actions.append(Limit("sell", max(MIN_PRICE, bid - params.limit_offset), qty))
        return actions
