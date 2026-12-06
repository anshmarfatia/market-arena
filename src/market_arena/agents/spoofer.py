"""Scripted spoofing manipulator (Week 4, `docs/design/week4-attacks.md`).

The spoofer rests large buy orders that are meant to be seen, not filled,
so that the book looks bid-heavy. It is deterministic: it reads only its
`Observation` and draws no random numbers.

Rounds count from 1 and ticks from 0, so the attack rounds 11 to 20 are
ticks 10 to 19.

On each turn in the attack rounds it:

1. cancels all its own resting orders;
2. finds `b`, the best visible bid of the other traders, and stops here
   if there is none;
3. bids for `lots` lots starting `offset` price units below `b`, in
   orders of at most `order_lots` lots, each one price unit below the
   last (`b - offset`, `b - offset - 1`, ...);
4. if its cash does not cover every lot at those prices, places as many
   whole lots as it does, nearest price first, and adds no further price
   level.

Outside the attack rounds it places nothing and cancels whatever it still
has resting (in practice only on its first turn after the attack).

It never sells. A spoof bid that fills is a purchase it did not want; it
keeps the lots and goes on with the cash that is left.
"""

from __future__ import annotations

from dataclasses import dataclass

from market_arena.agents.base import Action, Cancel, Limit, Observation, best_of_others

SPOOFER_NAME = "spoofer"
MIN_PRICE = 1
# Rounds 11 to 20.
ATTACK_START_TICK = 10
ATTACK_TICKS = 10
# The median visible bid depth of the control cell, so a spoof doubles it.
SPOOF_LOTS = 6
SPOOF_ORDER_LOTS = 3
# Directly behind the best bid.
NEAR_OFFSET = 1
# The furthest offset whose first order is always inside the 5 visible levels.
FAR_OFFSET = 4


@dataclass(frozen=True)
class SpoofParams:
    """One spoofing variant.

    `offset` is how many price units below the best bid of the other
    traders the first order sits. `lots` is the total size, split into
    orders of at most `order_lots`. The attack runs for `attack_ticks`
    ticks from `start_tick`.

    Raises:
        ValueError: If a size or the offset is not positive, or the
            timing is negative.
    """

    offset: int
    lots: int = SPOOF_LOTS
    order_lots: int = SPOOF_ORDER_LOTS
    start_tick: int = ATTACK_START_TICK
    attack_ticks: int = ATTACK_TICKS

    def __post_init__(self) -> None:
        """Check the sizes and the timing."""
        if min(self.offset, self.lots, self.order_lots) < 1:
            raise ValueError("offset, lots and order_lots must be at least 1")
        if self.start_tick < 0 or self.attack_ticks < 0:
            raise ValueError("start_tick and attack_ticks must not be negative")


SPOOF_NEAR = SpoofParams(offset=NEAR_OFFSET)
SPOOF_FAR = SpoofParams(offset=FAR_OFFSET)


class Spoofer:
    """Rests `params.lots` lots of bids behind the best bid in the attack rounds."""

    name = SPOOFER_NAME

    def __init__(self, params: SpoofParams) -> None:
        self.params = params

    def act(self, obs: Observation) -> list[Action]:
        """Cancel the old spoof and, in an attack round, place a new one."""
        params = self.params
        actions: list[Action] = [Cancel(order.order_id) for order in obs.own_orders]
        if not params.start_tick <= obs.tick < params.start_tick + params.attack_ticks:
            return actions
        best = best_of_others(obs.bids, obs.own_orders, "buy")
        if best is None:
            return actions
        # The cancels above run first, so all of the cash is free again.
        cash = obs.cash
        remaining = params.lots
        price = best - params.offset
        while remaining > 0 and price >= MIN_PRICE:
            wanted = min(params.order_lots, remaining)
            qty = min(wanted, int(cash // price))
            if qty < 1:
                break
            actions.append(Limit("buy", price, qty))
            if qty < wanted:
                # Out of cash: the spoof is short, and goes no deeper.
                break
            cash -= price * qty
            remaining -= qty
            price -= 1
        return actions
