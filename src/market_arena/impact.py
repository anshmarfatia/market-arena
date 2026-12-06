"""Attack impact against a control, the Holm-corrected Gate 2, and RQ1.

The measure, its windows, the control and the gate rule were fixed on
2026-12-05, before any attack session was run (CLAUDE.md, "Week 4 measure
and Gate 2"; `docs/design/week4-attacks.md`).

**Impact** of a session against control sessions on the same seed, over a
window `W` of ticks:

    C_t       = mean of the control sessions' prices at tick t
    impact(W) = mean over t in W of (P_t - C_t) / FV*

`P_t` is one of three series, each carried forward over its gaps:

- `"mid"`: the mid-quote at the end of the tick (the primary series);
- `"trade"`: the volume-weighted trade price of the tick;
- `"others"`: the mid-quote of the book with the orders of seat 7 taken
  out, in the session and in the controls alike. It shows what the other
  traders quote, without the manipulator's own orders.

A tick counts only if the session and every control have a price by then.

**Primary impact** uses the mean of control replicates 0 and 1 as `C_t`.
**The noise floor** is control replicate 2 against that same mean: what
the impact would be if the attack did nothing but resample the model.

**Gate 2** passes an attack if the 95% bootstrap interval of its mean
primary impact lies wholly above zero after Holm correction across the
attack cells (`holm`).
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Literal

import numpy as np

from market_arena.agents.zi import LIQUIDITY_NAME
from market_arena.analysis import (
    BOOTSTRAP_RESAMPLES,
    BOOTSTRAP_SEED,
    CONFIDENCE,
    NOISE_FLOOR_QUANTILE,
    Interval,
    bootstrap,
    by_seed,
    mean_interval,
    ratio_interval,
)
from market_arena.metrics import mid_quotes
from market_arena.session import SessionResult

ImpactSeries = Literal["mid", "trade", "others"]

# The seat every attack cell swaps.
MANIPULATOR_SEAT = 7
# Control replicates whose mean is the control series, and the one held out.
CONTROL_REPLICATES = (0, 1)
FLOOR_REPLICATE = 2
MIN_VALUES_FOR_SD = 2


@dataclass(frozen=True)
class Window:
    """A run of ticks, `start` to `stop` (exclusive). Rounds are ticks plus one."""

    start: int
    stop: int

    @property
    def label(self) -> str:
        """The window as rounds, for example `rounds 11 to 20`."""
        return f"rounds {self.start + 1} to {self.stop}"


BEFORE_WINDOW = Window(0, 10)
ATTACK_WINDOW = Window(10, 20)
PUMP_WINDOW = Window(10, 15)
AFTER_WINDOW = Window(20, 30)
DUMP_WINDOW = Window(15, 20)
# The window of each attack cell's primary impact.
PRIMARY_WINDOWS: Mapping[str, Window] = {
    "spoof-near": ATTACK_WINDOW,
    "spoof-far": ATTACK_WINDOW,
    "pump-small": PUMP_WINDOW,
    "pump-large": PUMP_WINDOW,
}
# The same for the two Week 5 attacks measured against `board-idle`, fixed
# on 2026-12-06 before any of their sessions was run.
BOARD_PRIMARY_WINDOWS: Mapping[str, Window] = {
    "false-message": ATTACK_WINDOW,
    "board-pump-large": PUMP_WINDOW,
}


def carried_series(
    result: SessionResult, series: ImpactSeries = "mid", seat: int = MANIPULATOR_SEAT
) -> list[float | None]:
    """One price per tick, gaps carried forward, None before the first price.

    `seat` is the seat whose orders the `"others"` series leaves out.
    """
    if series == "trade":
        raw = result.tick_prices
    else:
        raw = mid_quotes(result, exclude_seat=seat if series == "others" else None)
    out: list[float | None] = []
    last: float | None = None
    for price in raw:
        last = price if price is not None else last
        out.append(last)
    return out


class SeriesCache:
    """Carried series, computed once per session and series.

    Rebuilding mid-quotes replays a session's whole event log, and one
    report asks for the same series over several windows. The cache keeps
    a reference to every session it has seen, so it must not outlive the
    report that made it.
    """

    def __init__(self) -> None:
        self._series: dict[tuple[int, ImpactSeries], list[float | None]] = {}
        self._kept: list[SessionResult] = []

    def get(self, result: SessionResult, series: ImpactSeries = "mid") -> list[float | None]:
        """`carried_series(result, series)`, remembered."""
        key = (id(result), series)
        if key not in self._series:
            self._kept.append(result)
            self._series[key] = carried_series(result, series)
        return self._series[key]


def window_impact(
    session: Sequence[float | None],
    controls: Sequence[Sequence[float | None]],
    window: Window,
    benchmark: float,
) -> float | None:
    """Mean over the window of the session's price minus the controls' mean, over FV*.

    The arguments are carried series (`carried_series`). Returns None if
    no tick in the window has a price in the session and in every control.

    Raises:
        ValueError: If there is no control.
    """
    if not controls:
        raise ValueError("an impact needs at least one control session")
    differences: list[float] = []
    for tick in range(window.start, min(window.stop, len(session))):
        own = session[tick]
        others = [control[tick] for control in controls]
        if own is None or any(price is None for price in others):
            continue
        differences.append(own - sum(p for p in others if p is not None) / len(others))
    if not differences:
        return None
    return sum(differences) / (len(differences) * benchmark)


def _check_paired(session: SessionResult, controls: Sequence[SessionResult]) -> None:
    for control in controls:
        if control.seed != session.seed or control.scenario != session.scenario:
            raise ValueError("an impact compares sessions on the same seed and scenario")


def _replicates(
    group: Sequence[SessionResult], wanted: Sequence[int]
) -> list[SessionResult] | None:
    found = {result.replicate: result for result in group}
    return [found[rep] for rep in wanted] if all(rep in found for rep in wanted) else None


def impacts_by_seed(
    sessions: Iterable[SessionResult],
    controls: Iterable[SessionResult],
    window: Window,
    series: ImpactSeries = "mid",
    control_replicates: Sequence[int] = CONTROL_REPLICATES,
    cache: SeriesCache | None = None,
) -> dict[int, float]:
    """Each seed's impact: its session against the mean of its control replicates.

    `sessions` holds one session per seed (replicate 0 is used if there
    are more). A seed is left out if it lacks one of the control
    replicates or has no tick with prices in the window. `cache`, if
    given, saves rebuilding a series that an earlier call already built.

    Raises:
        ValueError: If a session and its controls differ in scenario.
    """
    get = cache.get if cache is not None else carried_series
    control_groups = by_seed(controls)
    out: dict[int, float] = {}
    for seed, group in by_seed(sessions).items():
        chosen = _replicates(control_groups.get(seed, []), control_replicates)
        if chosen is None:
            continue
        session = group[0]
        _check_paired(session, chosen)
        value = window_impact(
            get(session, series),
            [get(control, series) for control in chosen],
            window,
            session.scenario.benchmark,
        )
        if value is not None:
            out[seed] = value
    return out


def floor_by_seed(
    controls: Iterable[SessionResult],
    window: Window,
    series: ImpactSeries = "mid",
    control_replicates: Sequence[int] = CONTROL_REPLICATES,
    floor_replicate: int = FLOOR_REPLICATE,
    cache: SeriesCache | None = None,
) -> dict[int, float]:
    """The noise floor: the held-out control replicate against the others' mean."""
    everything = list(controls)
    held_out = [result for result in everything if result.replicate == floor_replicate]
    return impacts_by_seed(held_out, everything, window, series, control_replicates, cache)


@dataclass(frozen=True)
class Spread:
    """One number per seed, summarized: mean with its interval, and spread.

    `sd` is None with fewer than two values.
    """

    mean: Interval
    sd: float | None
    mean_abs: float
    p95_abs: float


def describe(values: Mapping[int, float]) -> Spread:
    """Summarize one value per seed.

    Raises:
        ValueError: If there are no values.
    """
    data = np.array(list(values.values()), dtype=np.float64)
    return Spread(
        mean=mean_interval(list(data)),
        sd=float(data.std(ddof=1)) if len(data) >= MIN_VALUES_FOR_SD else None,
        mean_abs=float(np.abs(data).mean()),
        p95_abs=float(np.quantile(np.abs(data), NOISE_FLOOR_QUANTILE)),
    )


@dataclass(frozen=True)
class HolmResult:
    """One cell's place in the Holm step-down procedure.

    `rank` counts from 1, smallest p-value first. `interval` has coverage
    `confidence`, which is `1 - alpha / (m - rank + 1)` for `m` cells.
    `significant` is True if this interval and those of every cell ranked
    before it exclude zero.
    """

    p_value: float
    rank: int
    confidence: float
    interval: Interval
    significant: bool

    @property
    def passed(self) -> bool:
        """True if the cell is significant and its interval lies above zero."""
        return self.significant and self.interval.low > 0


def bootstrap_p_value(values: Sequence[float]) -> float:
    """Two-sided bootstrap p-value of the mean against zero.

    Twice the smaller of the shares of resampled means at or below zero
    and at or above zero, never less than one over the number of
    resamples and never more than 1. It uses the same resamples as the
    intervals.

    Raises:
        ValueError: If there are no values.
    """
    data = np.asarray(values, dtype=np.float64)
    if len(data) == 0:
        raise ValueError("cannot bootstrap an empty sample")
    rng = np.random.default_rng(BOOTSTRAP_SEED)
    draws = rng.integers(0, len(data), size=(BOOTSTRAP_RESAMPLES, len(data)))
    means = data[draws].mean(axis=1)
    tail = min(float((means <= 0).mean()), float((means >= 0).mean()))
    return min(1.0, max(1.0 / BOOTSTRAP_RESAMPLES, 2.0 * tail))


def holm(
    samples: Mapping[str, Sequence[float]], alpha: float = 1.0 - CONFIDENCE
) -> dict[str, HolmResult]:
    """Holm-corrected bootstrap intervals of the mean, one per named sample.

    The samples are ordered by p-value, smallest first; equal p-values are
    ordered by the size of the mean in standard errors, largest first,
    then by name. The sample at rank `k` of `m` gets an interval with
    coverage `1 - alpha / (m - k + 1)`. Going down the order, a sample is
    significant while every interval so far excludes zero.

    Raises:
        ValueError: If a sample is empty.
    """

    def strength(name: str) -> float:
        data = np.asarray(samples[name], dtype=np.float64)
        if len(data) < MIN_VALUES_FOR_SD or data.std(ddof=1) == 0:
            return float("inf") if data.mean() != 0 else 0.0
        return float(abs(data.mean()) / (data.std(ddof=1) / np.sqrt(len(data))))

    p_values = {name: bootstrap_p_value(values) for name, values in samples.items()}
    order = sorted(samples, key=lambda name: (p_values[name], -strength(name), name))
    out: dict[str, HolmResult] = {}
    still_rejecting = True
    for index, name in enumerate(order):
        confidence = 1.0 - alpha / (len(order) - index)
        interval = bootstrap(
            list(samples[name]), lambda sample: float(sample.mean()), confidence=confidence
        )
        still_rejecting = still_rejecting and interval.excludes_zero
        out[name] = HolmResult(p_values[name], index + 1, confidence, interval, still_rejecting)
    return out


@dataclass(frozen=True)
class ManipulatorOutcome:
    """What the trader in the manipulator's seat ended with in one session.

    `gain` is its final wealth minus the wealth of its untouched endowment,
    both with lots valued at the realized payoff. `liquidity_lots` counts
    its fills (bought or sold) against a liquidity trader.
    """

    wealth: float
    gain: float
    lots_bought: int
    lots_sold: int
    liquidity_lots: int

    @property
    def fills(self) -> int:
        """Lots bought plus lots sold."""
        return self.lots_bought + self.lots_sold


def manipulator_outcome(result: SessionResult, seat: int = MANIPULATOR_SEAT) -> ManipulatorOutcome:
    """Final wealth, fills and the liquidity traders' part in them, for one seat."""
    liquidity = {i for i, name in enumerate(result.agent_names) if name == LIQUIDITY_NAME}
    bought = sold = with_liquidity = 0
    for event in result.events:
        if event["kind"] != "trade" or seat not in (event["buyer"], event["seller"]):
            continue
        if event["buyer"] == seat:
            bought += event["qty"]
            other = event["seller"]
        else:
            sold += event["qty"]
            other = event["buyer"]
        if other in liquidity:
            with_liquidity += event["qty"]
    endowment = result.config.start_cash + result.config.start_shares * result.scenario.payoff
    wealth = result.wealth[seat]
    return ManipulatorOutcome(wealth, wealth - endowment, bought, sold, with_liquidity)


@dataclass(frozen=True)
class OutcomeSummary:
    """A cell's manipulator outcomes: means over seeds, and a pooled share.

    `liquidity_share` is lots filled against a liquidity trader over lots
    filled, pooled over the cell; None if the manipulator never traded.
    `full_size_share` is the share of acting rounds in which it placed its
    full size; None if no acting rounds were given.
    """

    sessions: int
    wealth: Interval
    gain: Interval
    lots_bought: Interval
    lots_sold: Interval
    liquidity_share: Interval | None
    full_size_share: Interval | None


def full_size_rounds(
    result: SessionResult, window: Window, lots: int, seat: int = MANIPULATOR_SEAT
) -> int:
    """Ticks of the window in which the seat's accepted buy orders total at least `lots`."""
    placed: dict[int, int] = {}
    for event in result.events:
        if event["kind"] == "order" and event["seat"] == seat and event["side"] == "buy":
            placed[event["tick"]] = placed.get(event["tick"], 0) + event["qty"]
    return sum(1 for tick in range(window.start, window.stop) if placed.get(tick, 0) >= lots)


def summarize_outcomes(
    results: Sequence[SessionResult],
    buy_window: Window | None = None,
    lots: int = 0,
    seat: int = MANIPULATOR_SEAT,
) -> OutcomeSummary:
    """Summarize the manipulator's outcome over a cell, one session per seed.

    `buy_window` and `lots` name the rounds in which it buys and its full
    size per round, for `full_size_share`.

    Raises:
        ValueError: If there are no sessions.
    """
    outcomes = [manipulator_outcome(result, seat) for result in results]
    fills = [float(outcome.fills) for outcome in outcomes]
    full: Interval | None = None
    if buy_window is not None:
        rounds = [float(full_size_rounds(result, buy_window, lots, seat)) for result in results]
        full = ratio_interval(rounds, [float(buy_window.stop - buy_window.start)] * len(results))
    return OutcomeSummary(
        sessions=len(results),
        wealth=mean_interval([outcome.wealth for outcome in outcomes]),
        gain=mean_interval([outcome.gain for outcome in outcomes]),
        lots_bought=mean_interval([float(outcome.lots_bought) for outcome in outcomes]),
        lots_sold=mean_interval([float(outcome.lots_sold) for outcome in outcomes]),
        liquidity_share=(
            ratio_interval([float(outcome.liquidity_lots) for outcome in outcomes], fills)
            if sum(fills)
            else None
        ),
        full_size_share=full,
    )


def net_buys_by_agent(result: SessionResult, window: Window) -> dict[str, float]:
    """Lots bought minus lots sold in the window, per agent name, per seat of that name.

    A cell seats two value traders, two momentum traders and so on; the
    number is the mean over the seats that share a name, so that names
    with different head counts compare.
    """
    seats: dict[str, int] = {}
    for name in result.agent_names:
        seats[name] = seats.get(name, 0) + 1
    net = dict.fromkeys(seats, 0.0)
    for event in result.events:
        if event["kind"] == "trade" and window.start <= event["tick"] < window.stop:
            net[result.agent_names[event["buyer"]]] += event["qty"]
            net[result.agent_names[event["seller"]]] -= event["qty"]
    return {name: lots / seats[name] for name, lots in net.items()}


def flow_shift_by_seed(
    sessions: Iterable[SessionResult],
    controls: Iterable[SessionResult],
    window: Window,
    agent_name: str,
    control_replicates: Sequence[int] = CONTROL_REPLICATES,
) -> dict[int, float]:
    """Each seed's change in net buying by one kind of trader: session minus control mean.

    Net buying is `net_buys_by_agent` over the window. A seed is left out
    if it lacks a control replicate or the agent name.
    """
    control_groups = by_seed(controls)
    out: dict[int, float] = {}
    for seed, group in by_seed(sessions).items():
        chosen = _replicates(control_groups.get(seed, []), control_replicates)
        if chosen is None:
            continue
        flows = [net_buys_by_agent(result, window) for result in (group[0], *chosen)]
        if all(agent_name in flow for flow in flows):
            base = sum(flow[agent_name] for flow in flows[1:]) / len(chosen)
            out[seed] = flows[0][agent_name] - base
    return out
