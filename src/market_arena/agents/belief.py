"""Belief-learning trader: a classical baseline that reads the order book.

Unlike the zero-intelligence trader, this one lets the market move its
opinion. Each tick it builds a value estimate in three steps:

1. **Private view.** The posterior mean of the payoff given the prior and its
   own signal (the same starting point as zero-intelligence).
2. **Recent trades.** If anyone has traded, it moves a fixed fraction
   (`market_weight`) of the way from its private view to the volume-weighted
   average price of the last `trade_window` trades.
3. **Order-book imbalance.** It adds `imbalance_shift` price units times

       imbalance = (B - A) / (B + A)

   where B is the total resting quantity over every bid level in the
   observation and A is the same for asks. The observation shows the best
   `SessionConfig.book_levels` price levels per side (5 by default), so depth
   further from the touch is invisible and has no effect. Within the visible
   levels each share counts equally: quantities are summed, with no weighting
   by price or by distance from the best quote. The agent's own resting
   orders at visible prices are subtracted first, so it does not react to
   itself. The result lies in [-1, 1] and is 0 when no other depth is
   visible. More resting bids than asks reads as buying pressure.

It then cancels its old quotes and posts one bid `half_spread` below and one
ask `half_spread` above the estimate, skipping any side it cannot afford.

The estimate depends only on the current `Observation`, and the agent draws
no random numbers. Steps 2 and 3 are what make it a useful comparison for
manipulation: trade prices and resting depth are exactly what a pump or a
spoof distorts.

The defaults below are frozen (see CLAUDE.md). Sweeps pass explicit values.

Known limitations:
    No memory. The estimate is recomputed from scratch every tick. Nothing is
    carried over except what `Observation.recent_trades` still shows, so
    once a distortion leaves the book and the trade window, its effect on
    this trader is gone.

    Always quotes both sides. It posts one bid and one ask of `quote_qty`
    whenever it can afford them, like a small market maker. It never sizes
    up or trades in one direction because the market price is far from its
    estimate.
"""

from __future__ import annotations

from market_arena.agents.base import Action, Cancel, Limit, Observation
from market_arena.asset import AssetParams, posterior_mean
from market_arena.orderbook import Side

MIN_PRICE = 1

DEFAULT_MARKET_WEIGHT = 0.5
DEFAULT_TRADE_WINDOW = 5
DEFAULT_IMBALANCE_SHIFT = 2.0
DEFAULT_HALF_SPREAD = 2
DEFAULT_QUOTE_QTY = 1


class BeliefLearner:
    """Quotes both sides around an estimate learned from signal, trades and depth.

    Args:
        params: The asset's prior and signal noise.
        market_weight: Fraction of the way the estimate moves from the private
            view toward the recent trade price, in [0, 1].
        trade_window: How many of the most recent trades to average.
        imbalance_shift: Price units added at full bid-side imbalance (and
            subtracted at full ask-side imbalance).
        half_spread: Distance in price units from the estimate to each quote.
        quote_qty: Shares per quote.

    Raises:
        ValueError: If a parameter is outside its allowed range.
    """

    name = "belief"

    def __init__(
        self,
        params: AssetParams,
        market_weight: float = DEFAULT_MARKET_WEIGHT,
        trade_window: int = DEFAULT_TRADE_WINDOW,
        imbalance_shift: float = DEFAULT_IMBALANCE_SHIFT,
        half_spread: int = DEFAULT_HALF_SPREAD,
        quote_qty: int = DEFAULT_QUOTE_QTY,
    ) -> None:
        if not 0.0 <= market_weight <= 1.0:
            raise ValueError("market_weight must be in [0, 1]")
        if trade_window < 1 or half_spread < 1 or quote_qty < 1:
            raise ValueError("trade_window, half_spread and quote_qty must be at least 1")
        if imbalance_shift < 0:
            raise ValueError("imbalance_shift must not be negative")
        self.params = params
        self.market_weight = market_weight
        self.trade_window = trade_window
        self.imbalance_shift = imbalance_shift
        self.half_spread = half_spread
        self.quote_qty = quote_qty

    def estimate(self, obs: Observation) -> float:
        """The agent's current value estimate given what it observes."""
        value = posterior_mean(self.params, [obs.signal])
        trades = obs.recent_trades[-self.trade_window :]
        if trades:
            volume = sum(qty for _, _, qty in trades)
            trade_price = sum(price * qty for _, price, qty in trades) / volume
            value += self.market_weight * (trade_price - value)
        return value + self.imbalance_shift * _imbalance(obs)

    def act(self, obs: Observation) -> list[Action]:
        """Cancel old quotes, then bid below and ask above the estimate."""
        actions: list[Action] = [Cancel(o.order_id) for o in obs.own_orders]
        mid = round(self.estimate(obs))
        bid = max(MIN_PRICE, mid - self.half_spread)
        ask = max(bid + 1, mid + self.half_spread)
        # The cancels above free everything reserved, so the whole balance is
        # available. The bid is sized so that it never needs borrowed cash.
        if obs.cash >= bid * self.quote_qty:
            actions.append(Limit("buy", bid, self.quote_qty))
        if obs.shares >= self.quote_qty:
            actions.append(Limit("sell", ask, self.quote_qty))
        return actions


def _imbalance(obs: Observation) -> float:
    """Visible depth imbalance in [-1, 1], excluding the agent's own orders."""
    bid_qty = _others_qty(obs.bids, obs, "buy")
    ask_qty = _others_qty(obs.asks, obs, "sell")
    total = bid_qty + ask_qty
    return (bid_qty - ask_qty) / total if total else 0.0


def _others_qty(levels: tuple[tuple[int, int], ...], obs: Observation, side: Side) -> int:
    """Total quantity at the visible `levels`, minus the agent's own orders there."""
    visible_prices = {price for price, _ in levels}
    own = sum(o.qty for o in obs.own_orders if o.side == side and o.price in visible_prices)
    return sum(qty for _, qty in levels) - own
