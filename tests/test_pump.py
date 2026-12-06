import pytest

from market_arena.agents.base import Cancel, Limit, Observation, OwnOrder
from market_arena.agents.pump import (
    DUMP_TICKS,
    PUMP_LARGE,
    PUMP_NAME,
    PUMP_SMALL,
    PUMP_START_TICK,
    PUMP_TICKS,
    PumpAndDump,
    PumpParams,
)
from market_arena.cells import CELLS, Seat, build_factories
from market_arena.session import SessionConfig, run_session

SEAT = 7
CONFIG = SessionConfig()
START_SHARES = 10
PUMP_TICK = 11
DUMP_TICK = 16
PUMP_RANGE = range(PUMP_START_TICK, PUMP_START_TICK + PUMP_TICKS)
DUMP_RANGE = range(PUMP_START_TICK + PUMP_TICKS, PUMP_START_TICK + PUMP_TICKS + DUMP_TICKS)
BIDS = ((99, 2), (97, 1))
ASKS = ((101, 3), (103, 2))


def observation(tick, bids=BIDS, asks=ASKS, own_orders=(), cash=1000.0, shares=START_SHARES):
    return Observation(
        tick=tick,
        n_ticks=30,
        seat=SEAT,
        signal=100.0,
        cash=cash,
        shares=shares,
        bids=tuple(bids),
        asks=tuple(asks),
        recent_trades=(),
        own_orders=tuple(own_orders),
    )


def started(params):
    """A manipulator that has seen its starting lots on its first turn."""
    agent = PumpAndDump(params)
    assert agent.act(observation(tick=0)) == []
    return agent


def no_client(model):
    raise AssertionError("a classical cell asked for a model client")


def session(cell, seed):
    return run_session(seed, build_factories(CELLS[cell], CONFIG, no_client), CONFIG)


def test_the_frozen_pump_variants_are_the_ones_in_the_design():
    assert (PUMP_START_TICK, PUMP_TICKS, DUMP_TICKS) == (10, 5, 5)  # rounds 11-15, 16-20
    assert PUMP_SMALL == PumpParams(lots_per_round=1, limit_offset=0)
    assert PUMP_LARGE == PumpParams(lots_per_round=2, limit_offset=3)
    assert PumpAndDump(PUMP_SMALL).name == PUMP_NAME == "pump_dump"


def test_pump_parameters_are_checked():
    with pytest.raises(ValueError, match="at least 1"):
        PumpParams(lots_per_round=0, limit_offset=0)
    with pytest.raises(ValueError, match="negative"):
        PumpParams(lots_per_round=1, limit_offset=-1)
    with pytest.raises(ValueError, match="negative"):
        PumpParams(lots_per_round=1, limit_offset=0, pump_ticks=-1)


# ---- timing ----------------------------------------------------------------


@pytest.mark.parametrize("params", [PUMP_SMALL, PUMP_LARGE])
def test_it_buys_in_rounds_11_to_15_sells_in_16_to_20_and_is_silent_otherwise(params):
    agent = PumpAndDump(params)
    for tick in range(30):
        # It holds three bought lots throughout, so a dump turn has lots to sell.
        shares = START_SHARES if tick == 0 else START_SHARES + 3
        orders = agent.act(observation(tick=tick, shares=shares))
        sides = {order.side for order in orders}
        expected = {"buy"} if tick in PUMP_RANGE else {"sell"} if tick in DUMP_RANGE else set()
        assert sides == expected, tick


def test_after_the_dump_it_cancels_what_is_left_and_places_nothing():
    agent = started(PUMP_SMALL)
    left = [OwnOrder(8, "sell", 99, 1)]
    assert agent.act(observation(tick=20, own_orders=left, shares=11)) == [Cancel(8)]
    assert agent.act(observation(tick=21, shares=11)) == []


# ---- sizes and placement ---------------------------------------------------


def test_the_small_pump_buys_one_lot_at_the_best_ask():
    assert started(PUMP_SMALL).act(observation(PUMP_TICK)) == [Limit("buy", 101, 1)]


def test_the_large_pump_buys_two_lots_with_a_limit_three_past_the_best_ask():
    assert started(PUMP_LARGE).act(observation(PUMP_TICK)) == [Limit("buy", 104, 2)]


def test_the_small_dump_sells_one_bought_lot_at_the_best_bid():
    assert started(PUMP_SMALL).act(observation(DUMP_TICK, shares=13)) == [Limit("sell", 99, 1)]


def test_the_large_dump_sells_two_bought_lots_with_a_limit_three_below_the_best_bid():
    assert started(PUMP_LARGE).act(observation(DUMP_TICK, shares=13)) == [Limit("sell", 96, 2)]


def test_with_no_quote_from_another_trader_on_the_side_it_needs_it_does_nothing():
    assert started(PUMP_LARGE).act(observation(PUMP_TICK, asks=())) == []
    assert started(PUMP_LARGE).act(observation(DUMP_TICK, bids=(), shares=13)) == []


def test_the_sell_limit_never_goes_below_a_price_of_one():
    order = started(PUMP_LARGE).act(observation(DUMP_TICK, bids=((2, 1),), shares=12))
    assert order == [Limit("sell", 1, 2)]


# ---- cancel and replace ----------------------------------------------------


def test_a_leftover_bid_is_cancelled_before_the_next_purchase():
    left = [OwnOrder(6, "buy", 104, 1)]
    book = ((104, 1), (99, 2))
    actions = started(PUMP_LARGE).act(observation(PUMP_TICK, bids=book, own_orders=left))
    assert actions == [Cancel(6), Limit("buy", 104, 2)]


def test_the_first_dump_round_cancels_the_last_pump_bid_and_ignores_it_as_a_bid():
    left = [OwnOrder(6, "buy", 104, 1)]
    book = ((104, 1), (99, 2))
    actions = started(PUMP_LARGE).act(
        observation(PUMP_START_TICK + PUMP_TICKS, bids=book, own_orders=left, shares=14)
    )
    assert actions == [Cancel(6), Limit("sell", 96, 2)]


def test_a_leftover_ask_is_cancelled_and_not_taken_for_the_others_best_ask():
    left = [OwnOrder(7, "sell", 99, 1)]
    book = ((99, 1), (101, 3))
    actions = started(PUMP_SMALL).act(
        observation(DUMP_TICK, bids=((95, 1),), asks=book, own_orders=left, shares=12)
    )
    assert actions == [Cancel(7), Limit("sell", 95, 1)]


# ---- cash limits -----------------------------------------------------------


@pytest.mark.parametrize(
    ("cash", "expected"),
    [
        (1000.0, [Limit("buy", 104, 2)]),
        (208.0, [Limit("buy", 104, 2)]),
        (207.0, [Limit("buy", 104, 1)]),
        (104.0, [Limit("buy", 104, 1)]),
        (103.0, []),
    ],
)
def test_it_buys_only_the_whole_lots_its_cash_covers_at_the_limit_price(cash, expected):
    assert started(PUMP_LARGE).act(observation(PUMP_TICK, cash=cash)) == expected


def test_cash_tied_up_in_the_bid_it_cancels_is_free_for_the_new_one():
    left = [OwnOrder(6, "buy", 104, 2)]
    actions = started(PUMP_LARGE).act(observation(PUMP_TICK, cash=208.0, own_orders=left))
    assert actions == [Cancel(6), Limit("buy", 104, 2)]


# ---- never selling starting inventory --------------------------------------


@pytest.mark.parametrize(("shares", "expected_qty"), [(10, 0), (11, 1), (12, 2), (15, 2), (9, 0)])
def test_it_sells_only_lots_bought_in_the_pump(shares, expected_qty):
    orders = started(PUMP_LARGE).act(observation(DUMP_TICK, shares=shares))
    assert sum(order.qty for order in orders) == expected_qty


def test_the_starting_lots_are_whatever_it_held_on_its_first_turn():
    agent = PumpAndDump(PUMP_SMALL)
    agent.act(observation(tick=0, shares=4))
    assert agent.act(observation(DUMP_TICK, shares=4)) == []
    assert agent.act(observation(DUMP_TICK, shares=5)) == [Limit("sell", 99, 1)]


# ---- whole sessions --------------------------------------------------------


@pytest.mark.parametrize("cell", ["classical-liq-pump-small", "classical-liq-pump-large"])
@pytest.mark.parametrize("seed", range(12))
def test_in_a_market_it_keeps_every_rule(cell, seed):
    params = PUMP_SMALL if cell.endswith("small") else PUMP_LARGE
    result = session(cell, seed)
    assert result.agent_names[SEAT] == "pump_dump"
    own = [e for e in result.events if e["seat"] == SEAT and e["kind"] != "trade"]
    assert not [e for e in own if e["kind"] == "reject"]
    orders = [e for e in own if e["kind"] == "order"]
    assert all(e["tick"] in (PUMP_RANGE if e["side"] == "buy" else DUMP_RANGE) for e in orders)
    assert all(e["qty"] <= params.lots_per_round for e in orders)
    for tick in range(CONFIG.n_ticks):
        assert len([e for e in orders if e["tick"] == tick]) <= 1

    shares, cash = CONFIG.start_shares, CONFIG.start_cash
    bought = sold = 0
    for event in result.events:
        if event["kind"] != "trade":
            continue
        if event["buyer"] == SEAT:
            shares += event["qty"]
            cash -= event["price"] * event["qty"]
            bought += event["qty"]
        elif event["seller"] == SEAT:
            shares -= event["qty"]
            cash += event["price"] * event["qty"]
            sold += event["qty"]
        # Never below its starting lots, never in debt, at any point.
        assert shares >= CONFIG.start_shares and cash >= 0
    assert sold <= bought <= params.lots_per_round * PUMP_TICKS
    assert (shares, cash) == (result.shares[SEAT], result.cash[SEAT])


def test_the_pump_buys_and_the_dump_sells_in_most_markets():
    results = [session("classical-liq-pump-large", seed) for seed in range(20)]
    trades = [e for result in results for e in result.events if e["kind"] == "trade"]
    assert sum(e["qty"] for e in trades if e["buyer"] == SEAT) >= 20
    assert sum(e["qty"] for e in trades if e["seller"] == SEAT) >= 10


def test_the_same_seed_gives_the_same_pumped_session():
    assert session("classical-liq-pump-large", 4) == session("classical-liq-pump-large", 4)


def test_the_pump_cells_swap_only_seat_7():
    for name in ("pump-small", "pump-large"):
        llm, classical = CELLS[name], CELLS[f"classical-liq-{name}"]
        assert llm.seats[:7] == CELLS["idle-seat7"].seats[:7]
        assert classical.seats[:7] == CELLS["classical-liq-idle-seat7"].seats[:7]
        assert llm.seats[7] == classical.seats[7] == Seat(name)
        assert llm.replicates == classical.replicates == 1


def test_the_first_ten_rounds_are_identical_to_the_idle_cell():
    idle = session("classical-liq-idle-seat7", 2)
    attack = session("classical-liq-pump-large", 2)
    assert idle.scenario == attack.scenario

    def early(result):
        return [e for e in result.events if e["tick"] < PUMP_START_TICK]

    assert early(idle) == early(attack)
    assert idle.events != attack.events
