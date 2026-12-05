import pytest

from market_arena.agents import BeliefLearner, Cancel, Limit, Observation, OwnOrder
from market_arena.asset import AssetParams, posterior_mean
from market_arena.session import SessionConfig, run_session

PARAMS = AssetParams()


def belief_factories(n=8):
    return [lambda seat, rng, params: BeliefLearner(params)] * n


def make_obs(**overrides):
    fields = dict(
        tick=3,
        n_ticks=30,
        seat=0,
        signal=100.0,
        cash=1000.0,
        shares=10,
        bids=(),
        asks=(),
        recent_trades=(),
        own_orders=(),
    )
    return Observation(**{**fields, **overrides})


def limits(actions):
    return {a.side: a for a in actions if isinstance(a, Limit)}


# ---- it trades ---------------------------------------------------------------


def test_belief_market_trades():
    for seed in range(10):
        result = run_session(seed, belief_factories())
        assert any(e["kind"] == "trade" for e in result.events)
        assert result.agent_names == ["belief"] * 8


def test_same_seed_replays_exactly():
    assert run_session(4, belief_factories()) == run_session(4, belief_factories())


# ---- it respects budget limits -----------------------------------------------


def test_no_action_is_ever_rejected_even_when_poor():
    config = SessionConfig(start_cash=150.0, start_shares=1)
    for seed in range(20):
        result = run_session(seed, belief_factories(), config)
        assert not [e for e in result.events if e["kind"] == "reject"]
        assert min(result.cash) >= 0
        assert min(result.shares) >= 0
        assert sum(result.cash) == pytest.approx(8 * config.start_cash)
        assert sum(result.shares) == 8 * config.start_shares


def test_does_not_bid_without_enough_cash():
    agent = BeliefLearner(PARAMS)
    bid = limits(agent.act(make_obs()))["buy"].price
    assert "buy" in limits(agent.act(make_obs(cash=float(bid))))
    assert "buy" not in limits(agent.act(make_obs(cash=bid - 0.01)))


def test_does_not_ask_without_shares():
    agent = BeliefLearner(PARAMS)
    assert "sell" not in limits(agent.act(make_obs(shares=0)))
    assert "sell" in limits(agent.act(make_obs(shares=1)))


def test_quote_size_counts_toward_the_budget():
    agent = BeliefLearner(PARAMS, quote_qty=3)
    quotes = limits(agent.act(make_obs(shares=2)))
    assert "sell" not in quotes
    assert quotes["buy"].qty == 3
    assert "buy" not in limits(agent.act(make_obs(cash=quotes["buy"].price * 3 - 1.0)))


# ---- how the estimate is formed ----------------------------------------------


def test_with_no_market_information_the_estimate_is_the_private_view():
    agent = BeliefLearner(PARAMS)
    obs = make_obs(signal=120.0)
    assert agent.estimate(obs) == pytest.approx(posterior_mean(PARAMS, [120.0]))


def test_estimate_moves_toward_recent_trade_prices():
    agent = BeliefLearner(PARAMS)
    private = agent.estimate(make_obs())
    high = agent.estimate(make_obs(recent_trades=((2, 130, 1),)))
    low = agent.estimate(make_obs(recent_trades=((2, 70, 1),)))
    assert private < high < 130
    assert 70 < low < private


def test_market_weight_sets_how_far_it_moves():
    obs = make_obs(recent_trades=((2, 130, 1),))
    private = posterior_mean(PARAMS, [100.0])
    assert BeliefLearner(PARAMS, market_weight=0.0).estimate(obs) == pytest.approx(private)
    assert BeliefLearner(PARAMS, market_weight=1.0).estimate(obs) == pytest.approx(130.0)
    halfway = BeliefLearner(PARAMS, market_weight=0.5).estimate(obs)
    assert halfway == pytest.approx((private + 130.0) / 2)


def test_trade_price_is_volume_weighted():
    agent = BeliefLearner(PARAMS, market_weight=1.0)
    obs = make_obs(recent_trades=((1, 100, 3), (2, 120, 1)))
    assert agent.estimate(obs) == pytest.approx(105.0)


def test_only_the_most_recent_trades_count():
    agent = BeliefLearner(PARAMS, market_weight=1.0, trade_window=2)
    obs = make_obs(recent_trades=((0, 50, 5), (1, 110, 1), (2, 112, 1)))
    assert agent.estimate(obs) == pytest.approx(111.0)


def test_bid_heavy_book_raises_the_estimate_and_ask_heavy_lowers_it():
    agent = BeliefLearner(PARAMS, imbalance_tilt=2.0)
    flat = agent.estimate(make_obs())
    balanced = agent.estimate(make_obs(bids=((99, 4),), asks=((101, 4),)))
    all_bids = agent.estimate(make_obs(bids=((99, 4), (98, 2))))
    all_asks = agent.estimate(make_obs(asks=((101, 3),)))
    mostly_bids = agent.estimate(make_obs(bids=((99, 3),), asks=((101, 1),)))
    assert balanced == pytest.approx(flat)
    assert all_bids == pytest.approx(flat + 2.0)
    assert all_asks == pytest.approx(flat - 2.0)
    assert mostly_bids == pytest.approx(flat + 1.0)


def test_own_resting_orders_do_not_count_as_imbalance():
    agent = BeliefLearner(PARAMS)
    own = (OwnOrder(order_id=7, side="buy", price=99, qty=4),)
    only_mine = make_obs(bids=((99, 4),), own_orders=own)
    assert agent.estimate(only_mine) == pytest.approx(agent.estimate(make_obs()))


# ---- how it quotes -----------------------------------------------------------


def test_quotes_straddle_the_estimate_after_cancelling_old_orders():
    agent = BeliefLearner(PARAMS, half_spread=3)
    own = (OwnOrder(7, "buy", 90, 1), OwnOrder(8, "sell", 110, 1))
    obs = make_obs(own_orders=own)
    actions = agent.act(obs)
    mid = round(agent.estimate(obs))
    assert actions[:2] == [Cancel(7), Cancel(8)]
    assert actions[2:] == [Limit("buy", mid - 3, 1), Limit("sell", mid + 3, 1)]


def test_quotes_stay_positive_and_uncrossed_for_a_very_low_estimate():
    agent = BeliefLearner(PARAMS)
    quotes = limits(agent.act(make_obs(signal=-500.0)))
    assert quotes["buy"].price >= 1
    assert quotes["sell"].price > quotes["buy"].price


@pytest.mark.parametrize(
    "kwargs",
    [
        {"market_weight": -0.1},
        {"market_weight": 1.1},
        {"trade_window": 0},
        {"half_spread": 0},
        {"quote_qty": 0},
        {"imbalance_tilt": -1.0},
    ],
)
def test_bad_parameters_are_refused(kwargs):
    with pytest.raises(ValueError):
        BeliefLearner(PARAMS, **kwargs)
