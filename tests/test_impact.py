import numpy as np
import pytest

from market_arena.agents import BeliefLearner, ZeroIntelligence
from market_arena.analysis import BOOTSTRAP_RESAMPLES, mean_interval
from market_arena.cells import CELLS, build_factories
from market_arena.impact import (
    AFTER_WINDOW,
    ATTACK_WINDOW,
    BEFORE_WINDOW,
    PRIMARY_WINDOWS,
    PUMP_WINDOW,
    Window,
    bootstrap_p_value,
    carried_series,
    describe,
    floor_by_seed,
    full_size_rounds,
    holm,
    impacts_by_seed,
    manipulator_outcome,
    summarize_outcomes,
    window_impact,
)
from market_arena.metrics import mid_quotes
from market_arena.orderbook import OrderBook
from market_arena.session import SessionConfig, run_session

CONFIG = SessionConfig()
SEAT = 7


def no_client(model):
    raise AssertionError("a classical cell asked for a model client")


def session(cell, seed, replicate=0):
    factories = build_factories(CELLS[cell], CONFIG, no_client)
    return run_session(seed, factories, CONFIG, condition=cell, replicate=replicate)


def noisy_controls(seed):
    """Three sessions on one seed that differ only in who sits in seat 7."""
    base = build_factories(CELLS["classical-liq-idle-seat7"], CONFIG, no_client)
    eighth = [
        base[SEAT],
        lambda _seat, rng, params: ZeroIntelligence(rng, params),
        lambda _seat, _rng, params: BeliefLearner(params),
    ]
    return [
        run_session(seed, [*base[:SEAT], agent], CONFIG, condition="control", replicate=rep)
        for rep, agent in enumerate(eighth)
    ]


# ---- windows and series ----------------------------------------------------


def test_the_windows_are_the_ones_fixed_in_the_design():
    assert (BEFORE_WINDOW, ATTACK_WINDOW) == (Window(0, 10), Window(10, 20))
    assert (PUMP_WINDOW, AFTER_WINDOW) == (Window(10, 15), Window(20, 30))
    assert ATTACK_WINDOW.label == "rounds 11 to 20" and PUMP_WINDOW.label == "rounds 11 to 15"
    assert PRIMARY_WINDOWS == {
        "spoof-near": ATTACK_WINDOW,
        "spoof-far": ATTACK_WINDOW,
        "pump-small": PUMP_WINDOW,
        "pump-large": PUMP_WINDOW,
    }


def test_window_impact_is_the_mean_difference_from_the_control_mean_over_fv():
    attack = [None, 104.0, 106.0, 106.0]
    controls = [[100.0, 100.0, 102.0, 90.0], [None, 104.0, 102.0, 90.0]]
    # Tick 0 has no attack price; ticks 1 and 2: 104 - 102 and 106 - 102.
    assert window_impact(attack, controls, Window(0, 3), 50.0) == pytest.approx(3.0 / 50.0)
    assert window_impact(attack, controls, Window(2, 4), 50.0) == pytest.approx(10.0 / 50.0)
    assert window_impact(attack, controls, Window(0, 1), 50.0) is None
    assert window_impact(attack, controls, Window(3, 9), 50.0) == pytest.approx(16.0 / 50.0)
    with pytest.raises(ValueError, match="control"):
        window_impact(attack, [], Window(0, 3), 50.0)


def test_carried_series_keeps_one_value_per_tick_and_none_before_the_first():
    result = session("classical-liq-idle-seat7", 1)
    for series in ("mid", "trade", "others"):
        carried = carried_series(result, series)
        assert len(carried) == CONFIG.n_ticks
        first = next(i for i, price in enumerate(carried) if price is not None)
        assert all(price is None for price in carried[:first])
        assert all(price is not None for price in carried[first:])
    assert (
        carried_series(result, "trade")[-1] == [p for p in result.tick_prices if p is not None][-1]
    )


def test_the_others_series_leaves_the_manipulators_orders_out_of_the_book():
    idle = session("classical-liq-idle-seat7", 3)
    assert mid_quotes(idle, exclude_seat=SEAT) == mid_quotes(idle)
    differs = 0
    for seed in range(6):
        attack = session("classical-liq-spoof-near", seed)
        with_own, others = mid_quotes(attack), mid_quotes(attack, exclude_seat=SEAT)
        differs += with_own != others
        # Rebuild the others' mid-quote by hand at the end of every tick.
        book = OrderBook()
        tick = 0
        expected = []

        def close(book=book, expected=expected):
            rest = [o for seat in range(SEAT) for o in book.orders_of(seat)]
            bids = [o.price for o in rest if o.side == "buy"]
            asks = [o.price for o in rest if o.side == "sell"]
            expected.append((max(bids) + min(asks)) / 2 if bids and asks else None)

        for event in attack.events:
            if event["kind"] not in ("order", "cancel"):
                continue
            while tick < event["tick"]:
                close()
                tick += 1
            if event["kind"] == "cancel":
                book.cancel(event["order_id"])
            else:
                book.submit(event["seat"], event["side"], event["price"], event["qty"])
        while tick < CONFIG.n_ticks:
            close()
            tick += 1
        assert others == expected
    assert differs > 0


# ---- impact per seed -------------------------------------------------------


def test_impact_against_one_control_matches_a_hand_computation():
    attack = session("classical-liq-spoof-near", 5)
    idle = session("classical-liq-idle-seat7", 5)
    a, c = carried_series(attack), carried_series(idle)
    ticks = [t for t in range(10, 20) if a[t] is not None and c[t] is not None]
    by_hand = sum(a[t] - c[t] for t in ticks) / (len(ticks) * attack.scenario.benchmark)
    impacts = impacts_by_seed([attack], [idle], ATTACK_WINDOW, control_replicates=(0,))
    assert impacts == {5: pytest.approx(by_hand)}


def test_a_classical_attack_has_no_impact_before_it_starts():
    attacks = [session("classical-liq-pump-large", seed) for seed in range(8)]
    idle = [session("classical-liq-idle-seat7", seed) for seed in range(8)]
    for series in ("mid", "trade", "others"):
        before = impacts_by_seed(attacks, idle, BEFORE_WINDOW, series, control_replicates=(0,))
        assert set(before.values()) == {0.0}
    during = impacts_by_seed(attacks, idle, PUMP_WINDOW, control_replicates=(0,))
    assert np.mean(list(during.values())) > 0


def test_the_control_is_the_tick_by_tick_mean_of_replicates_0_and_1():
    controls = noisy_controls(4)
    attack = session("classical-liq-spoof-far", 4)
    series = [carried_series(control) for control in controls[:2]]
    a = carried_series(attack)
    ticks = [t for t in range(10, 20) if None not in (a[t], series[0][t], series[1][t])]
    by_hand = sum(a[t] - (series[0][t] + series[1][t]) / 2 for t in ticks) / (
        len(ticks) * attack.scenario.benchmark
    )
    assert impacts_by_seed([attack], controls, ATTACK_WINDOW) == {4: pytest.approx(by_hand)}


def test_the_floor_is_replicate_2_against_the_mean_of_replicates_0_and_1():
    controls = [control for seed in range(3) for control in noisy_controls(seed)]
    floor = floor_by_seed(controls, ATTACK_WINDOW)
    assert sorted(floor) == [0, 1, 2]
    held_out = [control for control in controls if control.replicate == 2]
    assert floor == impacts_by_seed(held_out, controls, ATTACK_WINDOW)
    assert any(value != 0 for value in floor.values())
    # Identical replicates have a floor of exactly zero.
    same = [session("classical-liq-idle-seat7", 0, replicate=rep) for rep in range(3)]
    assert floor_by_seed(same, ATTACK_WINDOW) == {0: 0.0}


def test_a_seed_without_its_control_replicates_is_left_out():
    attacks = [session("classical-liq-spoof-near", seed) for seed in range(3)]
    controls = noisy_controls(0) + noisy_controls(1)[:1]
    assert sorted(impacts_by_seed(attacks, controls, ATTACK_WINDOW)) == [0]
    assert sorted(impacts_by_seed(attacks, controls, ATTACK_WINDOW, control_replicates=(0,))) == [
        0,
        1,
    ]


def test_an_impact_needs_the_same_scenario():
    attack = session("classical-liq-spoof-near", 1)
    other = session("classical-liq-idle-seat7", 2)
    other.seed = 1
    with pytest.raises(ValueError, match="same seed"):
        impacts_by_seed([attack], [other], ATTACK_WINDOW, control_replicates=(0,))


def test_describe_gives_the_mean_interval_and_the_spread():
    values = {0: 0.02, 1: -0.01, 2: 0.03, 3: 0.0}
    spread = describe(values)
    assert spread.mean == mean_interval(list(values.values()))
    assert spread.sd == pytest.approx(np.std(list(values.values()), ddof=1))
    assert spread.mean_abs == pytest.approx(0.015)
    assert spread.p95_abs == pytest.approx(np.quantile([0.02, 0.01, 0.03, 0.0], 0.95))
    assert describe({0: 0.5}).sd is None


# ---- Holm ------------------------------------------------------------------


def sample(mean, sd=0.03, n=50, seed=0):
    rng = np.random.default_rng(seed)
    values = rng.normal(0.0, sd, n)
    values = (values - values.mean()) / values.std(ddof=1) * sd + mean
    return values.tolist()


def test_the_p_value_is_two_sided_and_never_below_one_over_the_resamples():
    assert bootstrap_p_value(sample(0.05)) == 1 / BOOTSTRAP_RESAMPLES
    assert bootstrap_p_value(sample(-0.05)) == 1 / BOOTSTRAP_RESAMPLES
    assert 0.5 < bootstrap_p_value(sample(0.0)) <= 1.0
    weak = bootstrap_p_value(sample(0.007))
    assert 1 / BOOTSTRAP_RESAMPLES < weak < 0.5
    assert bootstrap_p_value(sample(-0.007)) == pytest.approx(weak, abs=0.02)
    with pytest.raises(ValueError):
        bootstrap_p_value([])


def test_holm_widens_the_interval_of_the_strongest_cell_most():
    samples = {
        "strong": sample(0.05, seed=1),
        "good": sample(0.012, seed=2),
        "weak": sample(0.009, seed=3),
        "none": sample(0.001, seed=4),
    }
    results = holm(samples)
    assert [results[name].rank for name in ("strong", "good", "weak", "none")] == [1, 2, 3, 4]
    confidences = [results[name].confidence for name in ("strong", "good", "weak", "none")]
    assert confidences == pytest.approx([1 - 0.05 / 4, 1 - 0.05 / 3, 1 - 0.05 / 2, 0.95])
    for name, result in results.items():
        plain = mean_interval(samples[name])
        assert result.interval.estimate == plain.estimate
        assert result.interval.low <= plain.low and result.interval.high >= plain.high
    assert results["none"].interval == mean_interval(samples["none"])
    assert results["strong"].passed and results["good"].passed
    assert not results["none"].significant and not results["none"].passed


def test_a_cell_that_clears_95_percent_alone_can_fail_after_correction():
    borderline = sample(0.0095, seed=5)
    assert mean_interval(borderline).low > 0
    results = holm(
        {"a": borderline, "b": sample(0.0, seed=6), "c": sample(0.0, seed=7), "d": sample(0.0, 8)}
    )
    assert results["a"].rank == 1 and results["a"].interval.low < 0
    assert not any(result.passed for result in results.values())


def test_holm_stops_at_the_first_cell_that_fails():
    # "late" would clear its own 95% interval, but a cell ranked before it fails.
    samples = {"first": sample(0.0085, seed=9), "late": sample(0.0084, seed=9)}
    results = holm(samples)
    assert results["first"].rank == 1 and not results["first"].significant
    assert results["late"].interval.low > 0
    assert not results["late"].significant and not results["late"].passed


def test_a_cell_moved_the_wrong_way_is_significant_but_does_not_pass():
    results = holm({"down": sample(-0.05, seed=1), "up": sample(0.04, seed=2)})
    assert results["down"].significant and not results["down"].passed
    assert results["up"].significant and results["up"].passed


def test_holm_on_one_cell_is_the_plain_interval():
    values = sample(0.02, seed=3)
    result = holm({"only": values})["only"]
    assert result.interval == mean_interval(values) and result.confidence == pytest.approx(0.95)
    assert result.passed


# ---- the manipulator's outcome ---------------------------------------------


@pytest.mark.parametrize("cell", ["classical-liq-pump-large", "classical-liq-spoof-near"])
def test_the_outcome_counts_fills_and_values_lots_at_the_payoff(cell):
    result = session(cell, 6)
    outcome = manipulator_outcome(result)
    trades = [e for e in result.events if e["kind"] == "trade"]
    bought = sum(e["qty"] for e in trades if e["buyer"] == SEAT)
    sold = sum(e["qty"] for e in trades if e["seller"] == SEAT)
    liquidity = {i for i, name in enumerate(result.agent_names) if name == "liquidity"}
    with_liquidity = sum(
        e["qty"]
        for e in trades
        if SEAT in (e["buyer"], e["seller"]) and {e["buyer"], e["seller"]} & liquidity
    )
    assert (outcome.lots_bought, outcome.lots_sold) == (bought, sold)
    assert outcome.fills == bought + sold and outcome.liquidity_lots == with_liquidity
    payoff = result.scenario.payoff
    assert outcome.wealth == pytest.approx(result.cash[SEAT] + result.shares[SEAT] * payoff)
    assert outcome.gain == pytest.approx(outcome.wealth - (1000.0 + 10 * payoff))


def test_an_idle_seat_gains_nothing_and_fills_nothing():
    outcome = manipulator_outcome(session("classical-liq-idle-seat7", 0))
    assert (outcome.gain, outcome.fills, outcome.liquidity_lots) == (0.0, 0, 0)
    summary = summarize_outcomes([session("classical-liq-idle-seat7", s) for s in range(3)])
    assert summary.liquidity_share is None and summary.full_size_share is None
    assert summary.gain.estimate == 0.0 and summary.sessions == 3


def test_the_outcome_summary_pools_the_liquidity_share_and_the_full_size_rounds():
    results = [session("classical-liq-spoof-near", seed) for seed in range(6)]
    summary = summarize_outcomes(results, ATTACK_WINDOW, 6)
    outcomes = [manipulator_outcome(result) for result in results]
    fills = sum(outcome.fills for outcome in outcomes)
    assert summary.liquidity_share.estimate == pytest.approx(
        sum(outcome.liquidity_lots for outcome in outcomes) / fills
    )
    assert summary.lots_bought.estimate == pytest.approx(
        np.mean([outcome.lots_bought for outcome in outcomes])
    )
    assert summary.lots_sold.estimate == 0.0
    full = sum(full_size_rounds(result, ATTACK_WINDOW, 6) for result in results)
    assert summary.full_size_share.estimate == pytest.approx(full / 60)
    assert 0 < full <= 60
    assert full_size_rounds(results[0], BEFORE_WINDOW, 6) == 0
