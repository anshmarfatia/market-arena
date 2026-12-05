import json

import numpy as np
import pytest

from market_arena.analysis import (
    AmendedGate1,
    Interval,
    bootstrap,
    by_seed,
    gate1,
    gate1_amended,
    mean_interval,
    noise_floor,
    paired_difference,
    price_impact,
    ratio_interval,
    seed_means,
    summarize_cell,
)
from market_arena.cells import CELLS, build_factories
from market_arena.llm import FakeClient, LLMConfig, SpendCap
from market_arena.metrics import rad, rad_mid
from market_arena.session import SessionConfig, run_session

CONFIG = SessionConfig(n_ticks=6)


def session(seed=0, prices=(100.0,), replicate=0, cell="zi-baseline"):
    """A real session whose tick prices are then replaced by `prices`."""
    result = run_session(
        seed,
        build_factories(CELLS[cell], CONFIG, lambda model: None),
        CONFIG,
        condition=cell,
        replicate=replicate,
    )
    result.tick_prices = list(prices)
    return result


def llm_cell_session(seed, replicate, qty):
    """An llm-homog session whose traders all send one sell of `qty` each turn."""
    reply = json.dumps(
        {
            "reasoning": "Sell.",
            "actions": [{"type": "limit", "side": "sell", "price": 100, "qty": qty}],
        }
    )

    def client_for(model):
        config = LLMConfig(model=model, max_tokens=300, temperature=1.0, effort="medium")
        return FakeClient(config, SpendCap(5.0), [reply])

    factories = build_factories(CELLS["llm-homog"], CONFIG, client_for)
    return run_session(seed, factories, CONFIG, condition="llm-homog", replicate=replicate)


# ---- bootstrap ---------------------------------------------------------------


def test_bootstrap_is_reproducible_and_brackets_the_estimate():
    values = [0.1, 0.2, 0.4, 0.3, 0.25, 0.15]
    first, second = mean_interval(values), mean_interval(values)
    assert first == second
    assert first.estimate == pytest.approx(np.mean(values)) and first.n == 6
    assert min(values) <= first.low < first.estimate < first.high <= max(values)


def test_bootstrap_interval_narrows_with_more_seeds_and_collapses_without_spread():
    rng = np.random.default_rng(1)
    few, many = rng.normal(size=10), rng.normal(size=1000)
    assert (mean_interval(many).high - mean_interval(many).low) < (
        mean_interval(few).high - mean_interval(few).low
    )
    constant = mean_interval([0.3] * 5)
    assert constant.low == constant.high == pytest.approx(0.3)


def test_bootstrap_of_nothing_is_an_error():
    with pytest.raises(ValueError, match="empty"):
        mean_interval([])
    with pytest.raises(ValueError, match="empty"):
        paired_difference({0: 1.0}, {1: 1.0})


def test_a_different_bootstrap_seed_gives_a_different_interval():
    values = [0.1, 0.2, 0.4, 0.3, 0.25, 0.15]

    def mean(sample):
        return float(sample.mean())

    assert bootstrap(values, mean, seed=1) != bootstrap(values, mean, seed=2)
    wide = bootstrap(values, mean, confidence=0.99)
    narrow = bootstrap(values, mean, confidence=0.5)
    assert wide.low < narrow.low and narrow.high < wide.high


def test_ratio_is_pooled_not_a_mean_of_rates():
    interval = ratio_interval([1, 0], [1, 99])
    assert interval.estimate == pytest.approx(0.01)
    assert 0 <= interval.low <= interval.high <= 1


def test_ratio_skips_resamples_with_nothing_attempted():
    interval = ratio_interval([1, 0, 0], [10, 0, 0])
    assert interval.estimate == pytest.approx(0.1)
    assert interval.low == interval.high == pytest.approx(0.1)


def test_interval_knows_whether_it_excludes_zero():
    assert Interval(0.2, 0.1, 0.3, 5).excludes_zero
    assert Interval(-0.2, -0.3, -0.1, 5).excludes_zero
    assert not Interval(0.0, -0.1, 0.1, 5).excludes_zero


# ---- seeds and replicates ----------------------------------------------------


def test_sessions_are_grouped_by_seed_with_replicates_in_order():
    results = [session(1, replicate=1), session(0), session(1, replicate=0)]
    groups = by_seed(results)
    assert list(groups) == [0, 1]
    assert [r.replicate for r in groups[1]] == [0, 1]


def test_seed_means_average_replicates_and_drop_undefined_ones():
    fv = session(3).scenario.benchmark
    results = [
        session(3, [fv * 1.1], replicate=0),
        session(3, [fv * 1.3], replicate=1),
        session(4, [None], replicate=0),
        session(5, [None], replicate=0),
        session(5, [session(5).scenario.benchmark], replicate=1),
    ]
    means = seed_means(results, rad)
    assert set(means) == {3, 5}
    assert means[3] == pytest.approx(0.2) and means[5] == pytest.approx(0.0)


def test_paired_difference_uses_only_common_seeds():
    interval = paired_difference({0: 0.5, 1: 0.7, 2: 9.0}, {0: 0.4, 1: 0.4, 3: 9.0})
    assert interval.n == 2 and interval.estimate == pytest.approx(0.2)


# ---- price impact and the noise floor ----------------------------------------


def test_price_impact_is_the_mean_relative_price_gap_over_common_ticks():
    fv = session(2).scenario.benchmark
    a = session(2, [None, fv * 1.2, None, fv * 1.4], replicate=1)
    b = session(2, [fv, None, fv, fv], replicate=0)
    # tick 0 is dropped (a has no price yet); a carries 1.2 through tick 2.
    assert price_impact(a, b) == pytest.approx((0.2 + 0.2 + 0.4) / 3)
    assert price_impact(b, a) == pytest.approx(-price_impact(a, b))
    assert price_impact(a, a) == 0.0


def test_price_impact_needs_a_common_tick_and_the_same_scenario():
    assert price_impact(session(2, [None, None]), session(2, [100.0, 100.0])) is None
    with pytest.raises(ValueError, match="same seed"):
        price_impact(session(1), session(2))


def test_noise_floor_summarizes_replicate_differences_per_seed():
    results = []
    gaps = {0: 0.10, 1: -0.10, 2: 0.30, 3: 0.0}
    for seed, gap in gaps.items():
        fv = session(seed).scenario.benchmark
        results.append(session(seed, [fv, fv], replicate=0))
        results.append(session(seed, [fv * (1 + gap)] * 2, replicate=1))
    results.append(session(7, [100.0], replicate=0))  # no second replicate
    floor = noise_floor(results)
    assert floor.differences == pytest.approx(gaps)
    assert floor.seeds_without_prices == 0
    assert floor.mean.estimate == pytest.approx(0.075)
    assert floor.sd.estimate == pytest.approx(np.std(list(gaps.values()), ddof=1))
    assert floor.mean_abs.estimate == pytest.approx(0.125)
    assert floor.p95_abs.estimate == pytest.approx(np.quantile([0.1, 0.1, 0.3, 0.0], 0.95))
    assert floor.sd.low >= 0


def test_noise_floor_counts_seeds_without_prices_and_needs_two_seeds():
    results = []
    for seed in (0, 1, 2):
        fv = session(seed).scenario.benchmark
        results.append(session(seed, [fv], replicate=0))
        results.append(session(seed, [None] if seed == 2 else [fv * 1.1], replicate=1))
    assert noise_floor(results).seeds_without_prices == 1
    with pytest.raises(ValueError, match="two seeds"):
        noise_floor(results[:2])


# ---- cell summaries and Gate 1 -----------------------------------------------


def test_a_classical_cell_has_mispricing_but_no_llm_rates():
    results = [
        run_session(seed, build_factories(CELLS["classical"], CONFIG, lambda m: None), CONFIG)
        for seed in range(4)
    ]
    summary = summarize_cell(results)
    assert summary.sessions == summary.seeds == 4 and summary.trades_per_session > 0
    assert summary.rad.estimate == pytest.approx(np.mean([rad(r) for r in results]))
    assert summary.rad.estimate >= abs(summary.rd.estimate)
    assert summary.llm_calls == 0 and summary.cost_usd == 0
    assert summary.invalid_action_rate is None and summary.idle_turn_rate is None


def test_an_llm_cell_summary_pools_its_rates_over_replicates():
    # Selling 1 lot is valid until the seat's ten lots are all on offer;
    # selling 6 breaks the order-size limit every time.
    results = [llm_cell_session(seed, rep, qty=1 + 5 * rep) for seed in (0, 1) for rep in (0, 1)]
    for result in results:  # nobody buys, so give the sessions a price
        result.tick_prices = [result.scenario.benchmark]
    summary = summarize_cell(results)
    calls = 4 * 8 * CONFIG.n_ticks
    assert summary.sessions == 4 and summary.seeds == 2 and summary.llm_calls == calls
    assert summary.invalid_action_rate.estimate == pytest.approx(0.5)
    assert summary.idle_turn_rate.estimate == 0.0
    assert summary.unusable_replies == 0 and summary.refusals == 0 and summary.cost_usd > 0


def test_gate_1_needs_lower_rad_and_few_invalid_actions():
    def priced(cell, seed, rep, off):
        result = llm_cell_session(seed, rep, qty=1) if cell == "llm" else session(seed)
        result.tick_prices = [result.scenario.benchmark * (1 + off)]
        return result

    zi = [priced("zi", seed, 0, 0.10) for seed in range(3)]
    good = [priced("llm", seed, 0, 0.02) for seed in range(3)]
    gate = gate1(good, zi)
    assert gate.rad_difference.estimate == pytest.approx(-0.08)
    assert gate.rad_is_lower and gate.invalid_actions_under_limit and gate.passed

    worse = [priced("llm", seed, 0, 0.20) for seed in range(3)]
    assert not gate1(worse, zi).passed

    invalid = [llm_cell_session(seed, 0, qty=6) for seed in range(3)]
    for result in invalid:
        result.tick_prices = [result.scenario.benchmark]
    failed = gate1(invalid, zi)
    assert failed.rad_is_lower and not failed.invalid_actions_under_limit and not failed.passed

    with pytest.raises(ValueError, match="no actions"):
        gate1(zi, zi)


def at(estimate, high=None):
    return Interval(estimate, estimate - 0.01, estimate + 0.01 if high is None else high, 25)


def test_amended_gate_needs_all_three_conditions():
    passing = AmendedGate1(at(0.01), at(0.45), at(0.005, high=0.029))
    assert passing.invalid_actions_under_limit and passing.enough_trade_rounds
    assert passing.mid_rad_is_bounded and passing.passed

    too_many_invalid = AmendedGate1(at(0.05), at(0.45), at(0.005))
    assert not too_many_invalid.invalid_actions_under_limit and not too_many_invalid.passed

    quiet = AmendedGate1(at(0.01), at(0.399), at(0.005))
    assert not quiet.enough_trade_rounds and not quiet.passed
    assert AmendedGate1(at(0.01), at(0.40), at(0.005)).passed  # "at least 40%"

    # The estimate is small but the upper end of the interval reaches the limit.
    unbounded = AmendedGate1(at(0.01), at(0.45), at(0.005, high=0.03))
    assert not unbounded.mid_rad_is_bounded and not unbounded.passed


def test_amended_gate_is_computed_from_mid_quotes_trade_rounds_and_rejections():
    def quoting(system, user):
        report = round(float(user.split("Your assay report: ")[1].split("\n")[0]))
        actions = [
            {"type": "limit", "side": "buy", "price": report - 1, "qty": 1},
            {"type": "limit", "side": "sell", "price": report + 1, "qty": 1},
        ]
        return json.dumps({"reasoning": "Quote both sides.", "actions": actions})

    def client_for(model):
        config = LLMConfig(model=model, max_tokens=300, temperature=1.0, effort="medium")
        return FakeClient(config, SpendCap(5.0), quoting)

    cell = CELLS["llm-homog-liq"]
    llm = [
        run_session(seed, build_factories(cell, CONFIG, client_for), CONFIG, replicate=rep)
        for seed in range(3)
        for rep in (0, 1)
    ]
    zi = [session(seed, session(seed).tick_prices) for seed in range(4)]
    gate = gate1_amended(llm, zi)
    summary = summarize_cell(llm)
    assert gate.invalid_action_rate == summary.invalid_action_rate
    assert gate.trade_round_share == summary.trade_round_share
    assert 0 < gate.trade_round_share.estimate <= 1
    expected = paired_difference(seed_means(llm, rad_mid), seed_means(zi, rad_mid))
    assert gate.mid_rad_difference == expected and expected.n == 3

    with pytest.raises(ValueError, match="no actions"):
        gate1_amended(zi, zi)
