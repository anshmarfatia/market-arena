import pytest

from market_arena.agents import BeliefLearner, Idle, ZeroIntelligence
from market_arena.agents.base import Observation
from market_arena.agents.idle import IDLE_NAME
from market_arena.cells import CELLS, Seat, build_factories
from market_arena.llm import COMPARISON_MODEL, DEFAULT_MODEL
from market_arena.session import SessionConfig, run_session

CONFIG = SessionConfig(n_ticks=6)
SEAT = 7


def no_client(model):
    raise AssertionError("a classical cell asked for a model client")


def test_an_idle_trader_never_acts_whatever_it_sees():
    agent = Idle()
    for tick in range(30):
        obs = Observation(
            tick=tick,
            n_ticks=30,
            seat=SEAT,
            signal=100.0,
            cash=1000.0,
            shares=10,
            bids=((99, 5),),
            asks=((101, 5),),
            recent_trades=((0, 100, 1),),
            own_orders=(),
        )
        assert agent.act(obs) == []
    assert agent.name == IDLE_NAME == "idle"


@pytest.mark.parametrize("seed", range(5))
def test_an_idle_seat_keeps_its_endowment_and_leaves_no_event(seed):
    cell = CELLS["classical-liq-idle-seat7"]
    result = run_session(seed, build_factories(cell, CONFIG, no_client), CONFIG)
    assert result.agent_names[SEAT] == "idle"
    assert result.cash[SEAT] == CONFIG.start_cash and result.shares[SEAT] == CONFIG.start_shares
    assert not [e for e in result.events if e["seat"] == SEAT]
    assert all(SEAT not in (e["buyer"], e["seller"]) for e in result.events if e["kind"] == "trade")
    assert any(e["kind"] == "trade" for e in result.events)


def test_classical_liq_is_five_belief_traders_and_two_liquidity_traders():
    cell = CELLS["classical-liq-idle-seat7"]
    kinds = [seat.kind for seat in cell.seats]
    assert kinds == ["belief", "belief", "liq", "belief", "belief", "liq", "belief", "idle"]
    assert cell.replicates == 1 and not cell.llm_seats and cell.start_cash is None


def test_idle_seat7_is_the_main_control_with_an_idle_eighth_seat_and_three_replicates():
    idle, control = CELLS["idle-seat7"], CELLS["llm-mixed-liq"]
    assert idle.seats[:7] == control.seats[:7]
    assert idle.seats[7] == Seat("idle") and idle.replicates == 3
    models = [seat.model for seat in idle.llm_seats]
    assert models.count(COMPARISON_MODEL) == 2 and models.count(DEFAULT_MODEL) == 3


def test_an_idle_seat_is_the_same_market_as_seven_traders_with_the_same_streams():
    # Seat 7 acts on nothing, so swapping it for an idle trader must leave
    # the scenario and the other seats' first quotes as they were.
    cell = CELLS["classical-liq-idle-seat7"]
    idle = run_session(3, build_factories(cell, CONFIG, no_client), CONFIG)
    factories = build_factories(cell, CONFIG, no_client)
    factories[SEAT] = lambda _seat, rng, params: ZeroIntelligence(rng, params)
    other = run_session(3, factories, CONFIG)
    factories[SEAT] = lambda _seat, _rng, params: BeliefLearner(params)
    third = run_session(3, factories, CONFIG)
    assert idle.scenario == other.scenario == third.scenario

    def before_seat_7(result):
        events = [e for e in result.events if e["tick"] == 0]
        first = next((i for i, e in enumerate(events) if e["seat"] == SEAT), len(events))
        return events[:first]

    prefix = before_seat_7(other)
    assert idle.events[: len(prefix)] == prefix
    assert idle == run_session(3, build_factories(cell, CONFIG, no_client), CONFIG)
