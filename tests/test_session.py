import numpy as np
import pytest

from market_arena.agents import Limit, ZeroIntelligence
from market_arena.asset import AssetParams, draw_scenario, posterior_mean
from market_arena.metrics import filled_prices, rad
from market_arena.session import ROBUSTNESS_START_CASH, SessionConfig, run_session


def zi_factories(n=8):
    return [lambda seat, rng, params: ZeroIntelligence(rng, params)] * n


def test_cash_and_shares_are_conserved():
    config = SessionConfig()
    for seed in range(20):
        result = run_session(seed, zi_factories(), config)
        assert sum(result.cash) == pytest.approx(8 * config.start_cash)
        assert sum(result.shares) == 8 * config.start_shares


def test_no_borrowing_and_no_short_selling():
    for seed in range(20):
        result = run_session(seed, zi_factories())
        assert min(result.cash) >= 0
        assert min(result.shares) >= 0


def test_same_seed_replays_exactly():
    a = run_session(7, zi_factories())
    b = run_session(7, zi_factories())
    assert a.events == b.events
    assert a.tick_prices == b.tick_prices


def test_different_seeds_differ():
    assert run_session(1, zi_factories()).events != run_session(2, zi_factories()).events


def test_swapping_one_seat_keeps_the_scenario_and_other_streams():
    """The property the paired design relies on."""

    class Silent:
        name = "silent"

        def act(self, obs):
            return []

    control = run_session(3, zi_factories())
    swapped = zi_factories()
    swapped[7] = lambda seat, rng, params: Silent()
    treated = run_session(3, swapped)
    assert control.scenario == treated.scenario

    def first_orders(r):
        return [
            (e["seat"], e["side"], e["price"])
            for e in r.events
            if e["tick"] == 0 and e["kind"] == "order" and e["seat"] != 7
        ]

    assert first_orders(control) == first_orders(treated)


def test_invalid_orders_are_rejected_and_logged():
    class Greedy:
        name = "greedy"

        def act(self, obs):
            return [
                Limit("buy", 10_000, 5),
                Limit("sell", 50, 5),
                Limit("sell", 50, 5),
                Limit("sell", 50, 5),
                Limit("buy", 100, 99),
            ]

    result = run_session(0, [lambda s, r, p: Greedy()] * 2, SessionConfig(n_ticks=1))
    reasons = [e["reason"] for e in result.events if e["kind"] == "reject"]
    assert {"insufficient_cash", "insufficient_shares", "qty_cap"} <= set(reasons)
    assert min(result.cash) >= 0 and min(result.shares) >= 0


def test_posterior_mean_matches_the_formula():
    params = AssetParams(mu=100.0, sigma_v=20.0, sigma_e=10.0)
    # precisions: prior 1/400, each signal 1/100
    expected = (100 / 400 + (110 + 90 + 130) / 100) / (1 / 400 + 3 / 100)
    assert posterior_mean(params, [110.0, 90.0, 130.0]) == pytest.approx(expected)
    assert posterior_mean(params, []) == pytest.approx(100.0)


def test_benchmark_approaches_the_payoff_with_many_signals():
    scenario = draw_scenario(np.random.default_rng(0), 5000, AssetParams())
    assert abs(scenario.benchmark - scenario.payoff) < 1.0


def test_filled_prices_carry_forward():
    assert filled_prices([None, 100.0, None, 104.0]) == [100.0, 100.0, 104.0]


def test_zi_market_trades_and_has_finite_rad():
    result = run_session(0, zi_factories())
    assert any(e["kind"] == "trade" for e in result.events)
    assert 0 <= rad(result) < 1


def test_result_records_config_and_one_agent_name_per_seat():
    class Silent:
        name = "silent"

        def act(self, obs):
            return []

    config = SessionConfig(n_ticks=2)
    factories = zi_factories(3)
    factories[1] = lambda seat, rng, params: Silent()
    result = run_session(0, factories, config)
    assert result.config == config
    assert result.agent_names == ["zi", "silent", "zi"]


def test_omitted_config_is_recorded_as_the_default():
    assert run_session(0, zi_factories(2)).config == SessionConfig()


def test_default_session_config_is_frozen():
    # Every baseline cell uses these. Changing one invalidates comparisons
    # with sessions already run; see "Frozen baseline parameters" in CLAUDE.md.
    config = SessionConfig()
    assert config.n_ticks == 30
    assert config.start_cash == 1000.0
    assert config.start_shares == 10
    assert config.max_order_qty == 5
    assert config.book_levels == 5
    assert config.trade_history == 20
    assert config.asset == AssetParams(mu=100.0, sigma_v=20.0, sigma_e=10.0)
    assert config.message_board is False
    assert config.max_post_chars == 140
    assert config.board_history == 12


def test_start_cash_equals_the_expected_value_of_the_starting_shares():
    # A trader can then buy about as many lots as it can sell. At twice
    # this, buyers absorb what two sellers supply and prices sit too high.
    config = SessionConfig()
    assert config.start_cash == config.start_shares * config.asset.mu
    assert ROBUSTNESS_START_CASH == 2 * config.start_cash
