"""Diagnosis of the upward price bias: where prices sit and who trades.

The Week 3 LLM markets priced above FV*. Two explanations are tested here,
from saved logs only.

**Shrinkage to the prior.** Each trader's own estimate is the posterior
mean given its one signal, which sits closer to the prior mean than FV*
does (FV* pools every signal). A market that settles at the average of
those estimates is overpriced when FV* is below the prior mean and
underpriced by as much when it is above. It predicts a slope of 1 and an
intercept of 0 when the session's mean price is regressed on the mean
individual estimate, and a slope below 1 on FV*.

**Short-sale and cash asymmetry.** A trader who thinks the price is too
high can sell only the lots it holds; one who thinks it too low can buy
with all its cash. If that is the cause, prices rise with starting cash,
sellers run out of lots, and the bias does not change sign with FV*.

FV* and the mean individual estimate are both linear in the mean signal,
so the two regressions have the same fit (the same R squared). They differ
only in which one has slope 1 and intercept 0.

The two can also be separated exactly. RD splits into the RD the mean
individual estimate would have (`shrinkage_rd`, the same for every cell on
the same seeds) and the rest (`excess_rd`), which is how far prices sit
above the average trader's own estimate. `estimate_quantile` says where
the price sits among the traders' estimates: one half if the trader at the
margin is the middle one, more if buyers can absorb more than sellers can
supply.

Everything is one number per seed: a cell with replicates is averaged
within each seed first, and intervals are bootstrap intervals over seeds.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from functools import partial

import numpy as np
from numpy.typing import NDArray

from market_arena.analysis import Interval, bootstrap, mean_interval, seed_means
from market_arena.asset import posterior_mean
from market_arena.metrics import PriceSeries, filled_prices, price_series, rd
from market_arena.session import SessionResult

CASH_REJECT = "insufficient_cash"
SHARES_REJECT = "insufficient_shares"


@dataclass(frozen=True)
class Fit:
    """A least-squares line `y = intercept + slope * x` over `n` seeds."""

    slope: Interval
    intercept: Interval
    r_squared: float
    n: int


def _line(sample: NDArray[np.float64]) -> tuple[float, float]:
    """Slope and intercept of column 1 on column 0; NaN if x does not vary."""
    x, y = sample[:, 0], sample[:, 1]
    spread = float(((x - x.mean()) ** 2).sum())
    if spread == 0.0:
        return float("nan"), float("nan")
    slope = float(((x - x.mean()) * (y - y.mean())).sum() / spread)
    return slope, float(y.mean() - slope * x.mean())


def linear_fit(x: Mapping[int, float], y: Mapping[int, float]) -> Fit:
    """Regress `y` on `x` over the seeds both have.

    Raises:
        ValueError: If fewer than two seeds are shared or `x` does not vary.
    """
    common = sorted(set(x) & set(y))
    rows = np.array([(x[seed], y[seed]) for seed in common], dtype=np.float64).reshape(-1, 2)
    if len(rows) < 2 or np.isnan(_line(rows)[0]):  # noqa: PLR2004 - a line needs two points
        raise ValueError("a fit needs at least two seeds with different x")
    slope, intercept = _line(rows)
    residual = rows[:, 1] - (intercept + slope * rows[:, 0])
    total = float(((rows[:, 1] - rows[:, 1].mean()) ** 2).sum())
    return Fit(
        slope=bootstrap(rows, lambda sample: _line(sample)[0]),
        intercept=bootstrap(rows, lambda sample: _line(sample)[1]),
        r_squared=1.0 - float((residual**2).sum()) / total if total else 1.0,
        n=len(rows),
    )


def mean_price(result: SessionResult, series: PriceSeries = "trade") -> float | None:
    """The session's mean price over ticks, gaps carried forward; None if no price."""
    prices = filled_prices(price_series(result, series))
    return sum(prices) / len(prices) if prices else None


def mean_individual_estimate(result: SessionResult) -> float:
    """The mean over seats of each trader's posterior mean given its own signal."""
    estimates = _individual_estimates(result)
    return sum(estimates) / len(estimates)


def _individual_estimates(result: SessionResult) -> list[float]:
    scenario = result.scenario
    return [posterior_mean(scenario.params, [signal]) for signal in scenario.signals]


def shrinkage_rd(result: SessionResult) -> float:
    """The RD of a market priced at the mean individual estimate all session."""
    benchmark = result.scenario.benchmark
    return (mean_individual_estimate(result) - benchmark) / benchmark


def excess_rd(result: SessionResult, series: PriceSeries = "trade") -> float | None:
    """RD minus `shrinkage_rd`: mean of (P_t - mean individual estimate) / FV*."""
    value = rd(result, series)
    return None if value is None else value - shrinkage_rd(result)


def estimate_quantile(result: SessionResult, series: PriceSeries = "trade") -> float | None:
    """The share of seats whose own estimate is below the session mean price."""
    price = mean_price(result, series)
    if price is None:
        return None
    estimates = _individual_estimates(result)
    return sum(1 for estimate in estimates if estimate < price) / len(estimates)


@dataclass(frozen=True)
class PriceRegressions:
    """Session mean price regressed on FV* and on the mean individual estimate."""

    on_benchmark: Fit
    on_individual: Fit


def price_regressions(
    results: Sequence[SessionResult], series: PriceSeries = "trade"
) -> PriceRegressions:
    """Fit the cell's mean price per seed against both candidate anchors."""
    prices = seed_means(results, partial(mean_price, series=series))
    return PriceRegressions(
        on_benchmark=linear_fit(seed_means(results, lambda r: r.scenario.benchmark), prices),
        on_individual=linear_fit(seed_means(results, mean_individual_estimate), prices),
    )


@dataclass(frozen=True)
class RdBySide:
    """Mean RD over the seeds with FV* at or below the prior mean, and above it.

    Either is None if no seed falls on that side.
    """

    at_or_below: Interval | None
    above: Interval | None


def rd_by_side(results: Sequence[SessionResult], series: PriceSeries = "trade") -> RdBySide:
    """Split the cell's RD by whether FV* is above the prior mean."""
    values = seed_means(results, partial(rd, series=series))
    low_seeds = {r.seed for r in results if r.scenario.benchmark <= r.scenario.params.mu}
    low = [value for seed, value in values.items() if seed in low_seeds]
    high = [value for seed, value in values.items() if seed not in low_seeds]
    return RdBySide(
        at_or_below=mean_interval(low) if low else None,
        above=mean_interval(high) if high else None,
    )


@dataclass(frozen=True)
class RankFlow:
    """What the seats of one signal rank did, summed over sessions.

    Rank 0 is the seat with the lowest signal in its session. Order
    quantities count accepted orders; `bought` and `sold` count lots traded.
    """

    rank: int
    buy_order_qty: int
    sell_order_qty: int
    bought: int
    sold: int
    rejected_for_cash: int
    rejected_for_shares: int

    @property
    def net_bought(self) -> int:
        """Lots bought minus lots sold."""
        return self.bought - self.sold


def flow_by_signal_rank(results: Iterable[SessionResult]) -> list[RankFlow]:
    """Orders, trades and endowment rejections by the seat's signal rank."""
    totals: dict[int, list[int]] = {}
    for result in results:
        signals = result.scenario.signals
        order = sorted(range(len(signals)), key=lambda seat: (signals[seat], seat))
        rank_of = {seat: rank for rank, seat in enumerate(order)}
        for rank in rank_of.values():
            totals.setdefault(rank, [0] * 6)
        for event in result.events:
            kind = event["kind"]
            if kind == "order":
                totals[rank_of[event["seat"]]][0 if event["side"] == "buy" else 1] += event["qty"]
            elif kind == "trade":
                totals[rank_of[event["buyer"]]][2] += event["qty"]
                totals[rank_of[event["seller"]]][3] += event["qty"]
            elif kind == "reject" and event["reason"] in (CASH_REJECT, SHARES_REJECT):
                totals[rank_of[event["seat"]]][4 if event["reason"] == CASH_REJECT else 5] += 1
    return [RankFlow(rank, *totals[rank]) for rank in sorted(totals)]


@dataclass(frozen=True)
class Pressure:
    """Which side pushed, and which endowment ran out, over a cell.

    `buy_initiated_share` is the share of traded lots where the incoming
    order was the buy (it took a resting offer); None if nothing traded.
    `seats_out_of_lots` and `seats_out_of_cash` are shares of seat-sessions
    that ended with no lots, or with too little cash to buy one lot at FV*.
    """

    buy_order_share: float | None
    buy_initiated_share: float | None
    seats_out_of_lots: float
    seats_out_of_cash: float


def pressure(results: Sequence[SessionResult]) -> Pressure:
    """Summarize buying against selling pressure over the cell's sessions."""
    buy_orders = sell_orders = buy_initiated = traded = 0
    no_lots = no_cash = seats = 0
    for result in results:
        for event in result.events:
            if event["kind"] == "order":
                if event["side"] == "buy":
                    buy_orders += event["qty"]
                else:
                    sell_orders += event["qty"]
            elif event["kind"] == "trade":
                traded += event["qty"]
                buy_initiated += event["qty"] if event["seat"] == event["buyer"] else 0
        seats += len(result.shares)
        no_lots += sum(1 for held in result.shares if held == 0)
        no_cash += sum(1 for cash in result.cash if cash < result.scenario.benchmark)
    ordered = buy_orders + sell_orders
    return Pressure(
        buy_order_share=buy_orders / ordered if ordered else None,
        buy_initiated_share=buy_initiated / traded if traded else None,
        seats_out_of_lots=no_lots / seats,
        seats_out_of_cash=no_cash / seats,
    )
