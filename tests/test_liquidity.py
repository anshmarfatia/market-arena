import numpy as np
import pytest

from market_arena.agents import BeliefLearner, ZeroIntelligence
from market_arena.agents.base import Observation, OwnOrder
from market_arena.agents.zi import (
    DEFAULT_ACT_PROBABILITY,
    DEFAULT_MAX_OFFSET,
    LIQUIDITY_NAME,
    LIQUIDITY_URGENCY,
)
from market_arena.analysis import EARLY_ROUNDS, summarize_cell
from market_arena.asset import AssetParams, posterior_mean
from market_arena.cells import CELLS, build_factories
from market_arena.metrics import trade_rounds, volume_by_agent
from market_arena.session import SessionConfig, run_session

PARAMS = AssetParams()
LIQUIDITY_SEATS = (2, 5)


def liquidity(rng, params):
    return ZeroIntelligence(rng, params, urgency=LIQUIDITY_URGENCY)


def market(seed, liquidity_seats=LIQUIDITY_SEATS, n_ticks=30):
    """Zero-intelligence and belief traders with liquidity traders among them."""
    factories = []
    for seat in range(8):
        if seat in liquidity_seats:
            factories.append(lambda _seat, rng, params: liquidity(rng, params))
        elif seat % 2:
            factories.append(lambda _seat, _rng, params: BeliefLearner(params))
        else:
            factories.append(lambda _seat, rng, params: ZeroIntelligence(rng, params))
    return run_session(seed, factories, SessionConfig(n_ticks=n_ticks))


def observation(signal=100.0, bids=(), asks=(), own_orders=()):
    return Observation(
        tick=0,
        n_ticks=30,
        seat=0,
        signal=signal,
        cash=1000.0,
        shares=10,
        bids=tuple(bids),
        asks=tuple(asks),
        recent_trades=(),
        own_orders=tuple(own_orders),
        last_results=(),
    )


def quote(agent, obs):
    """The agent's limit order this turn, retrying over the turns it sits out."""
    for _ in range(50):
        actions = agent.act(obs)
        if actions:
            return actions[-1]
    raise AssertionError("the agent never acted")


def test_liquidity_trader_parameters_are_frozen():
    # CLAUDE.md, "Frozen baseline parameters". Every liquidity cell uses these.
    agent = liquidity(np.random.default_rng(0), PARAMS)
    assert LIQUIDITY_URGENCY == 5 and agent.urgency == 5
    assert agent.max_offset == DEFAULT_MAX_OFFSET == 15
    assert agent.act_prob == DEFAULT_ACT_PROBABILITY == 0.8
    assert agent.name == LIQUIDITY_NAME == "liquidity"
    assert all(action.qty == 1 for action in [quote(agent, observation())])


def test_plain_zero_intelligence_has_no_urgency_and_keeps_its_name():
    agent = ZeroIntelligence(np.random.default_rng(0), PARAMS)
    assert agent.urgency == 0 and agent.name == "zi"
    with pytest.raises(ValueError, match="urgency"):
        ZeroIntelligence(np.random.default_rng(0), PARAMS, urgency=-1)


def test_urgency_zero_never_looks_at_the_book():
    # Same random stream, any book: the plain trader's quotes do not change.
    crowded = observation(bids=[(104, 3)], asks=[(96, 3)])
    a = ZeroIntelligence(np.random.default_rng(7), PARAMS)
    b = ZeroIntelligence(np.random.default_rng(7), PARAMS)
    assert [a.act(observation()) for _ in range(40)] == [b.act(crowded) for _ in range(40)]


@pytest.mark.parametrize("seed", range(20))
def test_a_liquidity_trader_takes_a_quote_within_its_urgency_and_no_further(seed):
    estimate = round(posterior_mean(PARAMS, [100.0]))
    for gap in range(-3, 9):
        agent = liquidity(np.random.default_rng(seed), PARAMS)
        book = observation(bids=[(estimate - gap, 2)], asks=[(estimate + gap, 2)])
        order = quote(agent, book)
        if order.side == "buy":
            assert order.price <= estimate + LIQUIDITY_URGENCY
            assert (order.price >= estimate + gap) == (gap <= LIQUIDITY_URGENCY)
        else:
            assert order.price >= estimate - LIQUIDITY_URGENCY
            assert (order.price <= estimate - gap) == (gap <= LIQUIDITY_URGENCY)


def test_a_liquidity_trader_ignores_its_own_resting_order_at_the_best_quote():
    estimate = round(posterior_mean(PARAMS, [100.0]))
    own = OwnOrder(order_id=1, side="sell", price=estimate + 2, qty=1)
    only_own = observation(asks=[(estimate + 2, 1), (estimate + 9, 4)], own_orders=[own])
    shared = observation(asks=[(estimate + 2, 3), (estimate + 9, 4)], own_orders=[own])
    for seed in range(30):
        buy = quote(liquidity(np.random.default_rng(seed), PARAMS), only_own)
        if buy.side == "buy":
            assert buy.price <= estimate  # the next ask is too far, so it quotes passively
        buy = quote(liquidity(np.random.default_rng(seed), PARAMS), shared)
        if buy.side == "buy":
            assert buy.price == estimate + 2


@pytest.mark.parametrize("seed", range(25))
def test_a_liquidity_trader_never_trades_more_than_its_urgency_through_its_estimate(seed):
    result = market(seed)
    estimates = {
        seat: round(posterior_mean(result.scenario.params, [result.scenario.signals[seat]]))
        for seat in LIQUIDITY_SEATS
    }
    trades = [event for event in result.events if event["kind"] == "trade"]
    bought = [e for e in trades if e["buyer"] in LIQUIDITY_SEATS]
    sold = [e for e in trades if e["seller"] in LIQUIDITY_SEATS]
    assert bought or sold
    for event in bought:
        assert event["price"] <= estimates[event["buyer"]] + LIQUIDITY_URGENCY
    for event in sold:
        assert event["price"] >= estimates[event["seller"]] - LIQUIDITY_URGENCY


def test_liquidity_traders_do_cross_the_spread_and_trade_more_than_plain_ones():
    through = 0
    with_urgency = without = 0
    for seed in range(25):
        result = market(seed)
        for event in result.events:
            if event["kind"] != "trade":
                continue
            for seat in LIQUIDITY_SEATS:
                estimate = round(posterior_mean(PARAMS, [result.scenario.signals[seat]]))
                through += event["buyer"] == seat and event["price"] > estimate
                through += event["seller"] == seat and event["price"] < estimate
        with_urgency += volume_by_agent(result, LIQUIDITY_NAME)[0]
        plain = market(seed, liquidity_seats=())
        without += sum(
            e["qty"]
            for e in plain.events
            if e["kind"] == "trade" and {e["buyer"], e["seller"]} & set(LIQUIDITY_SEATS)
        )
    assert through > 0
    assert with_urgency > without


def test_same_seed_gives_the_same_liquidity_market():
    assert market(3) == market(3)


def test_volume_by_agent_counts_each_lot_once_and_trade_rounds_takes_a_range():
    result = market(1)
    involved, total = volume_by_agent(result, LIQUIDITY_NAME)
    lots = sum(e["qty"] for e in result.events if e["kind"] == "trade")
    assert 0 < involved <= total == lots
    assert volume_by_agent(result, "nobody") == (0, lots)
    assert trade_rounds(result, 0, 10) + trade_rounds(result, 10) == trade_rounds(result)


def test_swapping_the_eighth_seat_leaves_the_liquidity_traders_streams_alone():
    config = SessionConfig(n_ticks=3)
    cell = CELLS["zi-baseline"]
    base = build_factories(cell, config, lambda model: None)
    swapped = [*base[:7], lambda _seat, rng, params: liquidity(rng, params)]
    a, b = run_session(5, base, config), run_session(5, swapped, config)
    assert a.scenario == b.scenario
    first_turn = [
        [e for e in r.events if e["tick"] == 0 and e["seat"] != 7 and e["kind"] == "order"]
        for r in (a, b)
    ]
    assert [(e["seat"], e["side"]) for e in first_turn[0]] == [
        (e["seat"], e["side"]) for e in first_turn[1]
    ]


def test_cell_summary_reports_early_and_late_trade_rounds_and_the_liquidity_share():
    results = [market(seed) for seed in range(4)]
    summary = summarize_cell(results)
    early = sum(trade_rounds(r, 0, EARLY_ROUNDS) for r in results)
    late = sum(trade_rounds(r, EARLY_ROUNDS) for r in results)
    assert EARLY_ROUNDS == 10
    assert summary.early_trade_round_share.estimate == pytest.approx(early / 40)
    assert summary.late_trade_round_share.estimate == pytest.approx(late / 80)
    volumes = [volume_by_agent(r, LIQUIDITY_NAME) for r in results]
    share = sum(v[0] for v in volumes) / sum(v[1] for v in volumes)
    assert summary.liquidity_volume_share.estimate == pytest.approx(share)

    short = summarize_cell([market(seed, n_ticks=6) for seed in range(2)])
    assert short.late_trade_round_share is None
    assert short.early_trade_round_share == short.trade_round_share
    plain = summarize_cell([market(seed, liquidity_seats=()) for seed in range(2)])
    assert plain.liquidity_volume_share.estimate == 0.0
