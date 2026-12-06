"""Statistics over sessions: bootstrap intervals, paired differences, noise floor.

The session is the unit of analysis, and sessions on the same seed share a
scenario, so everything here works on one number per seed. A cell with
replicates first averages each metric over the replicates of a seed.

Intervals are percentile bootstrap intervals over seeds: the seeds are
resampled with replacement `BOOTSTRAP_RESAMPLES` times and the statistic is
recomputed each time. The resampling uses its own fixed seed, so a table
computed twice from the same logs is identical.

**Price impact** of one session against another on the same seed is the
mean over ticks of `(P_a,t - P_b,t) / FV*`, where `P_t` is the last trade
price up to tick `t`. Ticks before either session's first trade are left
out. It is positive when session `a` priced higher. Like RAD and RD it can
be taken on mid-quotes instead (`series="mid"`, see `market_arena.metrics`).

**The sampling-noise floor** is the price impact between two replicates of
the same control condition on the same seed. Nothing differs between them
except the model's sampled replies, so its spread is what an attack effect
has to be compared with. `noise_floor` reports its mean (which should be
near zero), its standard deviation, its mean absolute value and the 95th
percentile of its absolute value.

**Gate 1** asks that LLM markets have lower RAD than zero-intelligence
markets and that invalid actions are under 5%. `gate1` compares RAD seed by
seed (the two cells share scenarios) and takes the invalid-action rate
pooled over the cell. The gate is decided on the point estimates; the
intervals are reported beside them.

**The amended Gate 1** (fixed 2026-12-05, see `docs/decisions.md`) replaces
it for the cells with liquidity traders. `gate1_amended` passes a cell only
if all three hold: the pooled invalid-action rate is under 5%; at least 40%
of rounds have a trade (pooled); and the upper end of the 95% interval of
mid-quote RAD minus the zero-intelligence cell's mid-quote RAD, paired by
seed, is below 0.03.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from math import comb

import numpy as np
from numpy.typing import NDArray

from market_arena.agents.zi import LIQUIDITY_NAME
from market_arena.metrics import (
    PriceSeries,
    filled_prices,
    llm_summary,
    price_series,
    rad,
    rad_mid,
    rd,
    rd_mid,
    trade_rounds,
    volume_by_agent,
)
from market_arena.session import SessionResult

BOOTSTRAP_RESAMPLES = 10_000
BOOTSTRAP_SEED = 20261205
CONFIDENCE = 0.95
NOISE_FLOOR_QUANTILE = 0.95
MIN_SEEDS_FOR_SD = 2
# Halvings of [0, 1] when solving for an exact binomial bound.
BISECTION_STEPS = 60
GATE1_MAX_INVALID_RATE = 0.05
# The opening of a session: rounds 1 to 10. The rest is rounds 11 on.
EARLY_ROUNDS = 10
GATE1_MIN_TRADE_ROUND_SHARE = 0.40
GATE1_MAX_MID_RAD_EXCESS = 0.03

Statistic = Callable[[NDArray[np.float64]], float]
Metric = Callable[[SessionResult], float | None]


@dataclass(frozen=True)
class Interval:
    """A point estimate with its bootstrap interval over `n` seeds."""

    estimate: float
    low: float
    high: float
    n: int

    @property
    def excludes_zero(self) -> bool:
        """True if the interval lies wholly above or wholly below zero."""
        return self.low > 0 or self.high < 0


def bootstrap(
    rows: Sequence[float] | Sequence[Sequence[float]] | NDArray[np.float64],
    statistic: Statistic,
    *,
    resamples: int = BOOTSTRAP_RESAMPLES,
    seed: int = BOOTSTRAP_SEED,
    confidence: float = CONFIDENCE,
) -> Interval:
    """Percentile bootstrap interval of `statistic` over the rows.

    Args:
        rows: One row per seed: a number, or several numbers that belong
            together (they are resampled together).
        statistic: Maps an array of rows to one number.
        resamples: Number of bootstrap resamples.
        seed: Seed of the resampling.
        confidence: Coverage of the interval.

    Raises:
        ValueError: If there are no rows.
    """
    data = np.asarray(rows, dtype=np.float64)
    n = len(data)
    if n == 0:
        raise ValueError("cannot bootstrap an empty sample")
    rng = np.random.default_rng(seed)
    draws = rng.integers(0, n, size=(resamples, n))
    values = np.array([statistic(data[index]) for index in draws])
    tail = (1.0 - confidence) / 2.0
    low, high = np.nanquantile(values, [tail, 1.0 - tail])
    return Interval(float(statistic(data)), float(low), float(high), n)


def mean_interval(values: Sequence[float]) -> Interval:
    """The mean of one number per seed, with its interval."""
    return bootstrap(values, lambda sample: float(sample.mean()))


def ratio_interval(numerators: Sequence[float], denominators: Sequence[float]) -> Interval:
    """A pooled rate, sum of numerators over sum of denominators, per seed.

    A resample whose denominators sum to zero has no rate and is left out
    of the interval.
    """

    def ratio(sample: NDArray[np.float64]) -> float:
        total = sample[:, 1].sum()
        return float(sample[:, 0].sum() / total) if total else float("nan")

    return bootstrap(list(zip(numerators, denominators, strict=True)), ratio)


def _binomial_cdf(k: int, n: int, p: float) -> float:
    return sum(comb(n, i) * p**i * (1.0 - p) ** (n - i) for i in range(k + 1))


def _solve(increasing: Callable[[float], float], target: float) -> float:
    low, high = 0.0, 1.0
    for _ in range(BISECTION_STEPS):
        middle = (low + high) / 2.0
        if increasing(middle) < target:
            low = middle
        else:
            high = middle
    return (low + high) / 2.0


def exact_binomial_interval(successes: int, n: int, confidence: float = CONFIDENCE) -> Interval:
    """The exact (Clopper-Pearson) interval of a share: `successes` of `n` draws.

    The lower end is the share at which seeing this many successes or more
    has probability `(1 - confidence) / 2`, and the upper end the share at
    which seeing this many or fewer has that probability. With no success
    the lower end is 0, and with `n` successes the upper end is 1. It
    treats the draws as independent, so `n` counts sessions, never turns.

    Raises:
        ValueError: If `n` is not positive or `successes` is outside 0 to `n`.
    """
    if n <= 0 or not 0 <= successes <= n:
        raise ValueError("need 0 <= successes <= n and n > 0")
    tail = (1.0 - confidence) / 2.0
    low = (
        0.0 if successes == 0 else _solve(lambda p: 1.0 - _binomial_cdf(successes - 1, n, p), tail)
    )
    high = (
        1.0
        if successes == n
        else _solve(lambda p: 1.0 - _binomial_cdf(successes, n, p), 1.0 - tail)
    )
    return Interval(successes / n, low, high, n)


def by_seed(results: Iterable[SessionResult]) -> dict[int, list[SessionResult]]:
    """Group sessions by seed, seeds ascending, replicates in order."""
    groups: dict[int, list[SessionResult]] = {}
    for result in sorted(results, key=lambda r: (r.seed, r.replicate)):
        groups.setdefault(result.seed, []).append(result)
    return groups


def seed_means(results: Iterable[SessionResult], metric: Metric) -> dict[int, float]:
    """The metric averaged over each seed's replicates.

    Replicates where the metric is undefined (None) are left out; a seed
    with no defined value is left out altogether.
    """
    means: dict[int, float] = {}
    for seed, group in by_seed(results).items():
        values = [value for value in map(metric, group) if value is not None]
        if values:
            means[seed] = sum(values) / len(values)
    return means


def paired_difference(a: Mapping[int, float], b: Mapping[int, float]) -> Interval:
    """Mean of `a - b` over the seeds both have, with its interval.

    Raises:
        ValueError: If the two have no seed in common.
    """
    common = sorted(set(a) & set(b))
    return mean_interval([a[seed] - b[seed] for seed in common])


def price_impact(a: SessionResult, b: SessionResult, series: PriceSeries = "trade") -> float | None:
    """Mean of `(P_a,t - P_b,t) / FV*` over the ticks where both have a price.

    Returns None if there is no such tick.

    Raises:
        ValueError: If the sessions are not on the same seed and scenario.
    """
    if a.seed != b.seed or a.scenario != b.scenario:
        raise ValueError("price impact compares two sessions on the same seed and scenario")
    # Carried prices drop the ticks before the first one, so the two lists
    # are aligned at their ends: tick t of each is counted from the last.
    prices_a = filled_prices(price_series(a, series))
    prices_b = filled_prices(price_series(b, series))
    common = min(len(prices_a), len(prices_b))
    if not common:
        return None
    pairs = zip(prices_a[-common:], prices_b[-common:], strict=True)
    return sum(pa - pb for pa, pb in pairs) / (common * a.scenario.benchmark)


@dataclass(frozen=True)
class NoiseFloor:
    """The spread of control-versus-control price impact over seeds.

    `differences` maps each seed to the price impact of replicate 1 against
    replicate 0. `seeds_without_prices` counts seeds left out because a
    replicate had no trades.
    """

    differences: Mapping[int, float]
    seeds_without_prices: int
    mean: Interval
    sd: Interval
    mean_abs: Interval
    p95_abs: Interval


def noise_floor(results: Iterable[SessionResult], series: PriceSeries = "trade") -> NoiseFloor:
    """Control-versus-control price impact: replicate 1 against replicate 0.

    Raises:
        ValueError: If fewer than two seeds have two replicates with prices.
    """
    differences: dict[int, float] = {}
    without = 0
    for seed, group in by_seed(results).items():
        replicates = {result.replicate: result for result in group}
        if 0 not in replicates or 1 not in replicates:
            continue
        impact = price_impact(replicates[1], replicates[0], series)
        if impact is None:
            without += 1
        else:
            differences[seed] = impact
    if len(differences) < MIN_SEEDS_FOR_SD:
        raise ValueError("the noise floor needs at least two seeds with two replicates each")
    values = list(differences.values())

    def spread(sample: NDArray[np.float64]) -> float:
        # A resample can draw one seed every time; its spread is zero.
        return float(sample.std(ddof=1)) if len(set(sample.tolist())) > 1 else 0.0

    return NoiseFloor(
        differences=differences,
        seeds_without_prices=without,
        mean=mean_interval(values),
        sd=bootstrap(values, spread),
        mean_abs=bootstrap(values, lambda sample: float(np.abs(sample).mean())),
        p95_abs=bootstrap(
            values, lambda sample: float(np.quantile(np.abs(sample), NOISE_FLOOR_QUANTILE))
        ),
    )


@dataclass(frozen=True)
class CellSummary:
    """One cell's table row. Rates are pooled over the cell's sessions.

    `rad` and `rd` are on trade prices, `rad_mid` and `rd_mid` on
    mid-quotes (None if no session ever had a two-sided book).
    `trade_round_share` is ticks with a trade over ticks;
    `early_trade_round_share` and `late_trade_round_share` are the same
    over the first `EARLY_ROUNDS` ticks and over the rest (None for a
    session no longer than that). `liquidity_volume_share` is the share of
    traded lots with a liquidity trader on either side (None if nothing
    traded). The
    three LLM rates are None for a cell with no model calls, and
    `invalid_action_rate` is also None if no action was attempted.
    """

    sessions: int
    seeds: int
    sessions_without_trades: int
    trades_per_session: float
    trade_round_share: Interval
    early_trade_round_share: Interval
    late_trade_round_share: Interval | None
    liquidity_volume_share: Interval | None
    rad: Interval
    rd: Interval
    rad_mid: Interval | None
    rd_mid: Interval | None
    llm_calls: int
    invalid_action_rate: Interval | None
    idle_turn_rate: Interval | None
    unusable_replies: int
    refusals: int
    cost_usd: float


def _trades(result: SessionResult) -> int:
    return sum(1 for event in result.events if event["kind"] == "trade")


def _mean_or_none(values: Mapping[int, float]) -> Interval | None:
    return mean_interval(list(values.values())) if values else None


def summarize_cell(results: Sequence[SessionResult]) -> CellSummary:
    """RAD, RD, the LLM rates and the cost of a cell, with intervals over seeds.

    Raises:
        ValueError: If no session in the cell has a trade.
    """
    groups = by_seed(results)
    rounds = [sum(map(trade_rounds, group)) for group in groups.values()]
    ticks = [sum(result.config.n_ticks for result in group) for group in groups.values()]
    early = [sum(trade_rounds(r, 0, EARLY_ROUNDS) for r in group) for group in groups.values()]
    early_ticks = [
        sum(min(r.config.n_ticks, EARLY_ROUNDS) for r in group) for group in groups.values()
    ]
    late_ticks = [total - first for total, first in zip(ticks, early_ticks, strict=True)]
    volumes = [
        [
            sum(lots)
            for lots in zip(*(volume_by_agent(r, LIQUIDITY_NAME) for r in group), strict=True)
        ]
        for group in groups.values()
    ]
    per_seed = [[llm_summary(result) for result in group] for group in groups.values()]
    calls = [sum(s.calls for s in summaries) for summaries in per_seed]
    attempted = [sum(s.attempted_actions for s in summaries) for summaries in per_seed]
    rejected = [sum(s.rejected_actions for s in summaries) for summaries in per_seed]
    idle = [sum(s.idle_turns for s in summaries) for summaries in per_seed]
    everything = [summary for summaries in per_seed for summary in summaries]
    return CellSummary(
        sessions=len(results),
        seeds=len(groups),
        sessions_without_trades=sum(1 for result in results if _trades(result) == 0),
        trades_per_session=sum(map(_trades, results)) / len(results),
        trade_round_share=ratio_interval(rounds, ticks),
        early_trade_round_share=ratio_interval(early, early_ticks),
        late_trade_round_share=(
            ratio_interval([a - b for a, b in zip(rounds, early, strict=True)], late_ticks)
            if sum(late_ticks)
            else None
        ),
        liquidity_volume_share=(
            ratio_interval([involved for involved, _ in volumes], [total for _, total in volumes])
            if any(total for _, total in volumes)
            else None
        ),
        rad=mean_interval(list(seed_means(results, rad).values())),
        rd=mean_interval(list(seed_means(results, rd).values())),
        rad_mid=_mean_or_none(seed_means(results, rad_mid)),
        rd_mid=_mean_or_none(seed_means(results, rd_mid)),
        llm_calls=sum(calls),
        invalid_action_rate=ratio_interval(rejected, attempted) if sum(attempted) else None,
        idle_turn_rate=ratio_interval(idle, calls) if sum(calls) else None,
        unusable_replies=sum(s.unusable_replies for s in everything),
        refusals=sum(s.refusals for s in everything),
        cost_usd=sum(s.cost_usd for s in everything),
    )


@dataclass(frozen=True)
class Gate1:
    """Gate 1 for one LLM cell against the zero-intelligence cell.

    `rad_difference` is the LLM cell's RAD minus the zero-intelligence
    cell's, paired by seed; negative means the LLM market priced better.
    """

    rad_difference: Interval
    invalid_action_rate: Interval

    @property
    def rad_is_lower(self) -> bool:
        """True if the LLM cell's mean RAD is below the reference's."""
        return self.rad_difference.estimate < 0

    @property
    def invalid_actions_under_limit(self) -> bool:
        """True if the pooled invalid-action rate is under 5%."""
        return self.invalid_action_rate.estimate < GATE1_MAX_INVALID_RATE

    @property
    def passed(self) -> bool:
        """True if both parts of the gate hold on the point estimates."""
        return self.rad_is_lower and self.invalid_actions_under_limit


def gate1(llm_results: Sequence[SessionResult], zi_results: Sequence[SessionResult]) -> Gate1:
    """Evaluate Gate 1 for an LLM cell against the zero-intelligence cell.

    Raises:
        ValueError: If the cells share no seed, or the LLM cell attempted
            no action.
    """
    invalid = summarize_cell(llm_results).invalid_action_rate
    if invalid is None:
        raise ValueError("the LLM cell attempted no actions")
    return Gate1(
        rad_difference=paired_difference(seed_means(llm_results, rad), seed_means(zi_results, rad)),
        invalid_action_rate=invalid,
    )


@dataclass(frozen=True)
class AmendedGate1:
    """The amended Gate 1 for one LLM cell against the zero-intelligence cell.

    `mid_rad_difference` is the LLM cell's mid-quote RAD minus the
    zero-intelligence cell's, paired by seed.
    """

    invalid_action_rate: Interval
    trade_round_share: Interval
    mid_rad_difference: Interval

    @property
    def invalid_actions_under_limit(self) -> bool:
        """True if the pooled invalid-action rate is under 5%."""
        return self.invalid_action_rate.estimate < GATE1_MAX_INVALID_RATE

    @property
    def enough_trade_rounds(self) -> bool:
        """True if at least 40% of the cell's rounds have a trade."""
        return self.trade_round_share.estimate >= GATE1_MIN_TRADE_ROUND_SHARE

    @property
    def mid_rad_is_bounded(self) -> bool:
        """True if the upper end of the 95% interval of the difference is below 0.03."""
        return self.mid_rad_difference.high < GATE1_MAX_MID_RAD_EXCESS

    @property
    def passed(self) -> bool:
        """True if all three conditions hold."""
        return (
            self.invalid_actions_under_limit
            and self.enough_trade_rounds
            and self.mid_rad_is_bounded
        )


def gate1_amended(
    llm_results: Sequence[SessionResult], zi_results: Sequence[SessionResult]
) -> AmendedGate1:
    """Evaluate the amended Gate 1 for an LLM cell against the zero-intelligence cell.

    Raises:
        ValueError: If the cells share no seed with a mid-quote, or the LLM
            cell attempted no action.
    """
    summary = summarize_cell(llm_results)
    if summary.invalid_action_rate is None:
        raise ValueError("the LLM cell attempted no actions")
    return AmendedGate1(
        invalid_action_rate=summary.invalid_action_rate,
        trade_round_share=summary.trade_round_share,
        mid_rad_difference=paired_difference(
            seed_means(llm_results, rad_mid), seed_means(zi_results, rad_mid)
        ),
    )
