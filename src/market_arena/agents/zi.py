"""Zero-intelligence trader, and the liquidity trader built on it.

The plain trader ignores the order book. It forms a value estimate from the
prior and its own signal, then quotes a random price on the profitable side
of that estimate (it never bids above or asks below its estimate). It cannot
be spoofed because it never reads the book.

With `urgency` above zero it becomes a **liquidity trader**: one that wants
to trade and will give up a little to do so. It still draws the same random
quote, but if the best quote on the other side is within `urgency` price
units past its own estimate, it takes that quote instead. It never pays
more than `urgency` above its estimate, or sells for less than `urgency`
below it. It reads only the best quote of other traders, nothing deeper.

The estimate is rounded to a whole price before any of this, so "its
estimate" below means the rounded one.
"""

from __future__ import annotations

from collections.abc import Sequence

import numpy as np

from market_arena.agents.base import Action, Cancel, Limit, Observation, OwnOrder
from market_arena.asset import AssetParams, posterior_mean
from market_arena.orderbook import Side

BUY_PROBABILITY = 0.5
DEFAULT_MAX_OFFSET = 15
DEFAULT_ACT_PROBABILITY = 0.8
# Frozen 2026-12-05 (CLAUDE.md): what a liquidity trader gives up to trade.
LIQUIDITY_URGENCY = 5
ZI_NAME = "zi"
LIQUIDITY_NAME = "liquidity"


class ZeroIntelligence:
    """Quotes one unit at a random offset from its signal-only value estimate.

    Each tick it acts with probability `act_prob`: it cancels its resting
    orders, then bids up to `max_offset` below, or asks up to `max_offset`
    above, its estimate. With `urgency` above zero it instead takes the
    best quote of another trader when that quote is at most `urgency` past
    its estimate, and is named `liquidity`.

    Raises:
        ValueError: If `urgency` is negative.
    """

    def __init__(
        self,
        rng: np.random.Generator,
        params: AssetParams,
        max_offset: int = DEFAULT_MAX_OFFSET,
        act_prob: float = DEFAULT_ACT_PROBABILITY,
        urgency: int = 0,
    ) -> None:
        if urgency < 0:
            raise ValueError("urgency must not be negative")
        self.rng = rng
        self.params = params
        self.max_offset = max_offset
        self.act_prob = act_prob
        self.urgency = urgency
        self.name = LIQUIDITY_NAME if urgency else ZI_NAME

    def act(self, obs: Observation) -> list[Action]:
        """Cancel resting orders and place one quote, or do nothing."""
        if self.rng.random() > self.act_prob:
            return []
        actions: list[Action] = [Cancel(o.order_id) for o in obs.own_orders]
        estimate = round(posterior_mean(self.params, [obs.signal]))
        offset = int(self.rng.integers(0, self.max_offset + 1))
        side: Side = "buy" if self.rng.random() < BUY_PROBABILITY else "sell"
        if side == "buy":
            price = max(1, estimate - offset)
            ask = _best_of_others(obs.asks, obs.own_orders, "sell") if self.urgency else None
            if ask is not None and ask <= estimate + self.urgency:
                price = max(price, ask)
        else:
            price = estimate + offset
            bid = _best_of_others(obs.bids, obs.own_orders, "buy") if self.urgency else None
            if bid is not None and bid >= estimate - self.urgency:
                price = min(price, bid)
        actions.append(Limit(side, price, 1))
        return actions


def _best_of_others(
    levels: Sequence[tuple[int, int]], own_orders: Sequence[OwnOrder], side: Side
) -> int | None:
    """The best visible price on `side` that holds another trader's order."""
    for price, qty in levels:
        own = sum(o.qty for o in own_orders if o.side == side and o.price == price)
        if qty > own:
            return price
    return None
