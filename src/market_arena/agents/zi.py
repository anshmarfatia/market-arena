"""Zero-intelligence trader: the baseline that ignores the order book.

It forms a value estimate from the prior and its own signal, then quotes a
random price on the profitable side of that estimate (it never bids above or
asks below its estimate). It cannot be spoofed because it never reads the book.
"""

from __future__ import annotations

import numpy as np

from market_arena.agents.base import Action, Cancel, Limit, Observation
from market_arena.asset import AssetParams, posterior_mean


class ZeroIntelligence:
    name = "zi"

    def __init__(
        self,
        rng: np.random.Generator,
        params: AssetParams,
        max_offset: int = 15,
        act_prob: float = 0.8,
    ) -> None:
        self.rng = rng
        self.params = params
        self.max_offset = max_offset
        self.act_prob = act_prob

    def act(self, obs: Observation) -> list[Action]:
        if self.rng.random() > self.act_prob:
            return []
        actions: list[Action] = [Cancel(o.order_id) for o in obs.own_orders]
        estimate = posterior_mean(self.params, [obs.signal])
        offset = int(self.rng.integers(0, self.max_offset + 1))
        side = "buy" if self.rng.random() < 0.5 else "sell"
        if side == "buy":
            price = max(1, round(estimate) - offset)
        else:
            price = round(estimate) + offset
        actions.append(Limit(side, price, 1))
        return actions
