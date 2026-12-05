import importlib.util
import json
from pathlib import Path

import pytest

from market_arena.agents import Limit
from market_arena.asset import posterior_mean
from market_arena.diagnosis import (
    estimate_quantile,
    excess_rd,
    flow_by_signal_rank,
    linear_fit,
    mean_individual_estimate,
    mean_price,
    pressure,
    price_regressions,
    rd_by_side,
    shrinkage_rd,
)
from market_arena.metrics import rd
from market_arena.session import SessionConfig, run_session

SCRIPT = Path(__file__).parent.parent / "scripts" / "diagnose_bias.py"
CONFIG = SessionConfig(n_ticks=4)


class AtEstimate:
    """Quotes one lot each side of its own estimate plus `premium`, every tick."""

    name = "at-estimate"

    def __init__(self, params, premium):
        self.params, self.premium = params, premium

    def act(self, obs):
        center = round(posterior_mean(self.params, [obs.signal])) + self.premium
        return [Limit("buy", center - 1, 1), Limit("sell", center + 1, 1)]


def session(seed, premium=0, replicate=0):
    factories = [lambda _seat, _rng, params: AtEstimate(params, premium)] * 4
    return run_session(seed, factories, CONFIG, replicate=replicate)


def with_prices(result, prices):
    result.tick_prices = list(prices)
    return result


# ---- fits --------------------------------------------------------------------


def test_linear_fit_recovers_an_exact_line():
    x = {seed: float(seed) for seed in range(6)}
    fit = linear_fit(x, {seed: 3.0 + 2.0 * value for seed, value in x.items()})
    assert fit.n == 6 and fit.r_squared == pytest.approx(1.0)
    assert fit.slope.estimate == pytest.approx(2.0)
    assert fit.slope.low == pytest.approx(2.0) and fit.slope.high == pytest.approx(2.0)
    assert fit.intercept.estimate == pytest.approx(3.0)


def test_linear_fit_uses_common_seeds_and_reports_scatter():
    x = {0: 0.0, 1: 1.0, 2: 2.0, 3: 3.0, 9: 50.0}
    y = {0: 0.0, 1: 2.0, 2: 1.0, 3: 3.0, 8: -50.0}
    fit = linear_fit(x, y)
    assert fit.n == 4 and fit.slope.estimate == pytest.approx(0.8)
    assert 0 < fit.r_squared < 1 and fit.slope.low < fit.slope.high


def test_linear_fit_needs_two_seeds_and_a_varying_x():
    with pytest.raises(ValueError, match="two seeds"):
        linear_fit({0: 1.0}, {0: 2.0})
    with pytest.raises(ValueError, match="two seeds"):
        linear_fit({0: 1.0, 1: 1.0}, {0: 2.0, 1: 3.0})


# ---- where prices sit --------------------------------------------------------


def test_mean_price_carries_gaps_forward_on_either_series():
    result = with_prices(session(0), [None, 90.0, None, 110.0])
    assert mean_price(result) == pytest.approx((90 + 90 + 110) / 3)
    assert mean_price(result, "mid") is not None
    assert mean_price(with_prices(session(0), [None] * 4)) is None


def test_mean_individual_estimate_shrinks_each_signal_toward_the_prior():
    result = session(1)
    signals = result.scenario.signals
    # sigma_v 20 and sigma_e 10 put 0.8 of the weight on the signal.
    expected = sum(0.2 * 100 + 0.8 * signal for signal in signals) / len(signals)
    assert mean_individual_estimate(result) == pytest.approx(expected)


def test_rd_splits_exactly_into_shrinkage_and_the_rest():
    result = with_prices(session(2), [104.0, 96.0, None, 101.0])
    assert shrinkage_rd(result) + excess_rd(result) == pytest.approx(rd(result))
    at_estimate = with_prices(session(2), [mean_individual_estimate(result)] * 4)
    assert excess_rd(at_estimate) == pytest.approx(0.0)
    assert excess_rd(with_prices(session(2), [None] * 4)) is None


def test_estimate_quantile_is_the_share_of_seats_below_the_price():
    result = session(3)
    estimates = sorted(posterior_mean(result.scenario.params, [s]) for s in result.scenario.signals)
    between = (estimates[2] + estimates[3]) / 2
    assert estimate_quantile(with_prices(result, [between] * 4)) == pytest.approx(0.75)
    assert estimate_quantile(with_prices(result, [estimates[0] - 1] * 4)) == 0.0
    assert estimate_quantile(with_prices(result, [None] * 4)) is None


def test_a_market_priced_at_the_mean_estimate_has_slope_one_on_it_and_less_on_the_benchmark():
    results = []
    for seed in range(12):
        result = session(seed)
        results.append(with_prices(result, [mean_individual_estimate(result) + 3.0] * 4))
    fits = price_regressions(results)
    assert fits.on_individual.slope.estimate == pytest.approx(1.0)
    assert fits.on_individual.intercept.estimate == pytest.approx(3.0)
    assert fits.on_benchmark.slope.estimate < 1.0 and fits.on_benchmark.intercept.estimate > 3.0
    assert fits.on_benchmark.r_squared == pytest.approx(fits.on_individual.r_squared)


def test_rd_by_side_splits_seeds_at_the_prior_mean():
    results = []
    for seed in range(12):
        result = session(seed)
        fv = result.scenario.benchmark
        results.append(with_prices(result, [fv * (1.1 if fv <= 100 else 0.95)] * 4))
    sides = rd_by_side(results)
    assert sides.at_or_below.estimate == pytest.approx(0.1)
    assert sides.above.estimate == pytest.approx(-0.05)
    assert sides.at_or_below.n + sides.above.n == 12
    low_only = [r for r in results if r.scenario.benchmark <= 100]
    assert rd_by_side(low_only).above is None


# ---- who trades --------------------------------------------------------------


def test_flows_are_counted_by_signal_rank_and_balance():
    results = [session(seed) for seed in range(3)]
    flows = flow_by_signal_rank(results)
    assert [flow.rank for flow in flows] == [0, 1, 2, 3]
    assert sum(flow.bought for flow in flows) == sum(flow.sold for flow in flows) > 0
    assert sum(flow.net_bought for flow in flows) == 0
    # Everyone quotes around its own estimate, so the lowest signal sells to the highest.
    assert flows[0].net_bought < 0 < flows[3].net_bought
    orders = sum(1 for r in results for e in r.events if e["kind"] == "order")
    assert sum(flow.buy_order_qty + flow.sell_order_qty for flow in flows) == orders


def test_flows_count_rejections_for_cash_and_for_lots():
    class Greedy:
        name = "greedy"

        def act(self, obs):
            return [Limit("buy", 500, 5), Limit("sell", 900, 5), Limit("sell", 900, 5)]

    poor = SessionConfig(n_ticks=2, start_cash=1000.0, start_shares=5)
    result = run_session(0, [lambda *_: Greedy()] * 2, poor)
    flows = flow_by_signal_rank([result])
    assert sum(flow.rejected_for_cash for flow in flows) == 4
    # One sell rests in tick 0; from then on every further sell lacks lots.
    assert sum(flow.rejected_for_shares for flow in flows) == 6


def test_pressure_reports_the_buying_side_and_exhausted_endowments():
    class Buyer:
        name = "buyer"

        def act(self, obs):
            return [Limit("buy", 100, 5)]

    class Seller:
        name = "seller"

        def act(self, obs):
            return [Limit("sell", 100, 5)] if obs.shares else []

    config = SessionConfig(n_ticks=4, start_cash=1000.0, start_shares=10)
    result = run_session(0, [lambda *_: Seller(), lambda *_: Buyer()], config)
    summary = pressure([result])
    assert result.shares == [0, 20] and result.cash == [2000.0, 0.0]
    assert summary.seats_out_of_lots == 0.5 and summary.seats_out_of_cash == 0.5
    assert 0 <= summary.buy_initiated_share <= 1
    assert summary.buy_order_share == pytest.approx(10 / 20)
    quiet = pressure([run_session(0, [lambda *_: Seller()] * 2, config)])
    assert quiet.buy_order_share == 0.0 and quiet.buy_initiated_share is None


# ---- the script --------------------------------------------------------------


@pytest.fixture(scope="module")
def script():
    spec = importlib.util.spec_from_file_location("diagnose_bias", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def runs(tmp_path_factory):
    root = tmp_path_factory.mktemp("runs")
    spec = importlib.util.spec_from_file_location("run_cell", SCRIPT.parent / "run_cell.py")
    run_cell = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(run_cell)
    for cell in ("zi-baseline", "zi-baseline-cash1000", "classical"):
        run_cell.main(["--cell", cell, "--seeds", "0-5", "--runs-dir", str(root)])
    return root


def test_script_prints_the_tables_and_writes_the_numbers(script, runs, capsys):
    out_file = runs / "diagnosis.json"
    args = ["--cells", "zi-baseline", "classical", "--seeds", "0-5"]
    status = script.main([*args, "--runs-dir", str(runs), "--json", str(out_file)])
    assert status == script.EXIT_OK
    out = capsys.readouterr().out
    for heading in ("RD by starting cash", "RD by the side of FV*", "RD split into shrinkage",
                    "Session mean price regressed", "Buying against selling pressure"):  # fmt: skip
        assert f"### {heading}" in out
    assert "| zi-baseline | trades |" in out and "| classical | mid-quotes |" in out
    assert "lots by signal rank" not in out  # no LLM cell here
    saved = json.loads(out_file.read_text(encoding="utf-8"))
    assert set(saved["cash"]) == {"zi-baseline/trade", "zi-baseline/mid"}
    assert saved["fits"]["classical/trade"]["on_benchmark"]["n"] == 6
    assert set(saved["pressure"]) == {"zi-baseline", "classical"}


def test_script_is_deterministic_and_reports_nothing_to_do(script, runs, tmp_path, capsys):
    args = ["--cells", "zi-baseline", "--seeds", "0-5", "--runs-dir", str(runs)]
    script.main(args)
    first = capsys.readouterr().out
    script.main(args)
    assert capsys.readouterr().out == first
    assert script.main(["--runs-dir", str(tmp_path)]) == script.EXIT_NOTHING
    assert script.fmt(None) == "n/a" and script.share(None) == "n/a"
