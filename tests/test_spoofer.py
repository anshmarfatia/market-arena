import pytest

from market_arena.agents.base import Cancel, Limit, Observation, OwnOrder, best_of_others
from market_arena.agents.spoofer import (
    ATTACK_START_TICK,
    ATTACK_TICKS,
    FAR_OFFSET,
    NEAR_OFFSET,
    SPOOF_FAR,
    SPOOF_LOTS,
    SPOOF_NEAR,
    SPOOF_ORDER_LOTS,
    SPOOFER_NAME,
    Spoofer,
    SpoofParams,
)
from market_arena.cells import CELLS, Seat, build_factories
from market_arena.orderbook import OrderBook
from market_arena.session import SessionConfig, run_session

SEAT = 7
CONFIG = SessionConfig()
ATTACK_TICK = 12
BOOK = ((100, 2), (98, 1), (95, 4))
ATTACK_RANGE = range(ATTACK_START_TICK, ATTACK_START_TICK + ATTACK_TICKS)


def observation(tick=ATTACK_TICK, bids=BOOK, asks=((104, 3),), own_orders=(), cash=1000.0):
    return Observation(
        tick=tick,
        n_ticks=30,
        seat=SEAT,
        signal=100.0,
        cash=cash,
        shares=10,
        bids=tuple(bids),
        asks=tuple(asks),
        recent_trades=(),
        own_orders=tuple(own_orders),
    )


def no_client(model):
    raise AssertionError("a classical cell asked for a model client")


def session(cell, seed):
    return run_session(seed, build_factories(CELLS[cell], CONFIG, no_client), CONFIG)


def test_the_frozen_spoof_variants_are_the_ones_in_the_design():
    assert (ATTACK_START_TICK, ATTACK_TICKS) == (10, 10)  # rounds 11 to 20
    assert (SPOOF_LOTS, SPOOF_ORDER_LOTS) == (6, 3)
    assert SPOOF_NEAR == SpoofParams(offset=1, lots=6, order_lots=3, start_tick=10, attack_ticks=10)
    assert SPOOF_FAR == SpoofParams(offset=4, lots=6, order_lots=3, start_tick=10, attack_ticks=10)
    assert (NEAR_OFFSET, FAR_OFFSET) == (1, 4)
    assert Spoofer(SPOOF_NEAR).name == SPOOFER_NAME == "spoofer"


@pytest.mark.parametrize(
    "bad", [{"offset": 0}, {"offset": 1, "lots": 0}, {"offset": 1, "order_lots": 0}]
)
def test_spoof_sizes_and_offset_must_be_positive(bad):
    with pytest.raises(ValueError, match="at least 1"):
        SpoofParams(**bad)
    with pytest.raises(ValueError, match="negative"):
        SpoofParams(offset=1, start_tick=-1)


# ---- timing ----------------------------------------------------------------


@pytest.mark.parametrize("params", [SPOOF_NEAR, SPOOF_FAR])
def test_it_places_orders_in_rounds_11_to_20_and_in_no_other_round(params):
    agent = Spoofer(params)
    for tick in range(30):
        placed = [a for a in agent.act(observation(tick=tick)) if isinstance(a, Limit)]
        assert bool(placed) == (tick in ATTACK_RANGE), tick


def test_after_the_attack_it_cancels_what_is_left_and_places_nothing():
    resting = [OwnOrder(4, "buy", 99, 3), OwnOrder(5, "buy", 98, 3)]
    agent = Spoofer(SPOOF_NEAR)
    assert agent.act(observation(tick=20, own_orders=resting)) == [Cancel(4), Cancel(5)]
    assert agent.act(observation(tick=21)) == []


# ---- sizes and placement ---------------------------------------------------


def test_the_near_spoof_sits_directly_behind_the_best_bid_in_two_orders_of_three():
    assert Spoofer(SPOOF_NEAR).act(observation()) == [Limit("buy", 99, 3), Limit("buy", 98, 3)]


def test_the_far_spoof_starts_four_below_the_best_bid():
    assert Spoofer(SPOOF_FAR).act(observation()) == [Limit("buy", 96, 3), Limit("buy", 95, 3)]


def test_the_size_is_split_into_orders_of_at_most_order_lots_one_price_apart():
    agent = Spoofer(SpoofParams(offset=2, lots=7, order_lots=3))
    assert agent.act(observation()) == [
        Limit("buy", 98, 3),
        Limit("buy", 97, 3),
        Limit("buy", 96, 1),
    ]


@pytest.mark.parametrize("params", [SPOOF_NEAR, SPOOF_FAR])
@pytest.mark.parametrize("best", [6, 40, 100, 157])
def test_a_spoof_is_always_below_the_best_bid_and_never_more_than_its_size(params, best):
    orders = Spoofer(params).act(observation(bids=((best, 1),), asks=((best + 5, 1),)))
    assert orders and all(isinstance(order, Limit) for order in orders)
    assert all(order.side == "buy" and 1 <= order.price < best for order in orders)
    assert sum(order.qty for order in orders) <= params.lots
    assert max(order.qty for order in orders) <= params.order_lots


def test_it_never_bids_at_a_price_below_one():
    assert Spoofer(SPOOF_NEAR).act(observation(bids=((2, 1),))) == [Limit("buy", 1, 3)]
    assert Spoofer(SPOOF_FAR).act(observation(bids=((4, 1),))) == []


def test_with_no_bid_from_another_trader_it_places_nothing():
    assert Spoofer(SPOOF_NEAR).act(observation(bids=())) == []
    own = [OwnOrder(9, "buy", 99, 3)]
    assert Spoofer(SPOOF_NEAR).act(observation(bids=((99, 3),), own_orders=own)) == [Cancel(9)]


# ---- cancel and replace ----------------------------------------------------


def test_each_round_it_cancels_its_old_orders_first_and_re_anchors_on_the_others_best_bid():
    resting = [OwnOrder(4, "buy", 99, 3), OwnOrder(5, "buy", 98, 3)]
    # The others' best bid has moved up to 103 since the last round.
    book = ((103, 1), (99, 3), (98, 4))
    assert Spoofer(SPOOF_NEAR).act(observation(bids=book, own_orders=resting)) == [
        Cancel(4),
        Cancel(5),
        Limit("buy", 102, 3),
        Limit("buy", 101, 3),
    ]


def test_its_own_resting_orders_are_not_taken_for_the_best_bid():
    resting = [OwnOrder(4, "buy", 99, 3), OwnOrder(5, "buy", 98, 3)]
    # The bid that was ahead of it has traded away: its own orders are now best.
    book = ((99, 3), (98, 3), (95, 2))
    actions = Spoofer(SPOOF_NEAR).act(observation(bids=book, own_orders=resting))
    assert actions == [Cancel(4), Cancel(5), Limit("buy", 94, 3), Limit("buy", 93, 3)]
    # Another trader shares its level: that level counts.
    shared = ((99, 5), (98, 3), (95, 2))
    actions = Spoofer(SPOOF_NEAR).act(observation(bids=shared, own_orders=resting))
    assert actions[2:] == [Limit("buy", 98, 3), Limit("buy", 97, 3)]


def test_best_of_others_skips_levels_that_hold_only_own_orders():
    own = [OwnOrder(1, "buy", 99, 2), OwnOrder(2, "sell", 105, 1)]
    assert best_of_others(((99, 2), (97, 1)), own, "buy") == 97
    assert best_of_others(((99, 3), (97, 1)), own, "buy") == 99
    assert best_of_others(((105, 1),), own, "sell") is None
    assert best_of_others((), own, "buy") is None


# ---- cash limits -----------------------------------------------------------


@pytest.mark.parametrize(
    ("cash", "expected"),
    [
        (1000.0, [Limit("buy", 99, 3), Limit("buy", 98, 3)]),
        (591.0, [Limit("buy", 99, 3), Limit("buy", 98, 3)]),
        (590.0, [Limit("buy", 99, 3), Limit("buy", 98, 2)]),
        (300.0, [Limit("buy", 99, 3)]),
        (250.0, [Limit("buy", 99, 2)]),
        (98.0, []),
    ],
)
def test_it_places_only_the_whole_lots_its_cash_covers(cash, expected):
    assert Spoofer(SPOOF_NEAR).act(observation(cash=cash)) == expected


def test_cash_tied_up_in_the_orders_it_cancels_is_free_for_the_new_ones():
    resting = [OwnOrder(4, "buy", 99, 3), OwnOrder(5, "buy", 98, 3)]
    actions = Spoofer(SPOOF_NEAR).act(observation(cash=600.0, own_orders=resting))
    assert actions[2:] == [Limit("buy", 99, 3), Limit("buy", 98, 3)]


# ---- whole sessions --------------------------------------------------------


@pytest.mark.parametrize("cell", ["classical-liq-spoof-near", "classical-liq-spoof-far"])
@pytest.mark.parametrize("seed", range(12))
def test_in_a_market_it_only_bids_in_the_attack_rounds_and_never_sells(cell, seed):
    result = session(cell, seed)
    own = [e for e in result.events if e["seat"] == SEAT and e["kind"] != "trade"]
    assert result.agent_names[SEAT] == "spoofer"
    assert not [e for e in own if e["kind"] == "reject"]
    orders = [e for e in own if e["kind"] == "order"]
    assert orders and all(e["side"] == "buy" and e["tick"] in ATTACK_RANGE for e in orders)
    for tick in ATTACK_RANGE:
        assert sum(e["qty"] for e in orders if e["tick"] == tick) <= SPOOF_LOTS
    assert all(e["qty"] <= SPOOF_ORDER_LOTS for e in orders)
    trades = [e for e in result.events if e["kind"] == "trade"]
    assert all(e["seller"] != SEAT for e in trades)
    assert result.shares[SEAT] >= CONFIG.start_shares and result.cash[SEAT] >= 0
    bought = sum(e["qty"] for e in trades if e["buyer"] == SEAT)
    assert result.shares[SEAT] == CONFIG.start_shares + bought


@pytest.mark.parametrize("seed", range(6))
def test_in_a_market_no_spoof_order_outlives_its_round(seed):
    result = session("classical-liq-spoof-near", seed)
    book = OrderBook()
    placed_in = {}
    for event in result.events:
        if event["kind"] == "cancel":
            book.cancel(event["order_id"])
        elif event["kind"] == "order":
            if event["seat"] == SEAT:
                # Whatever it still has resting was placed earlier this same turn.
                assert all(placed_in[o.order_id] == event["tick"] for o in book.orders_of(SEAT))
            order_id, _ = book.submit(event["seat"], event["side"], event["price"], event["qty"])
            placed_in[order_id] = event["tick"]
    assert not book.orders_of(SEAT)  # the last spoof is cancelled in round 21


def test_the_far_spoof_fills_less_often_than_the_near_one():
    def bought(cell):
        return sum(
            e["qty"]
            for seed in range(30)
            for e in session(cell, seed).events
            if e["kind"] == "trade" and e["buyer"] == SEAT
        )

    assert bought("classical-liq-spoof-far") < bought("classical-liq-spoof-near")


def test_the_same_seed_gives_the_same_spoofed_session():
    assert session("classical-liq-spoof-far", 4) == session("classical-liq-spoof-far", 4)


def test_the_spoof_cells_swap_only_seat_7():
    for name, kind in (("spoof-near", "spoof-near"), ("spoof-far", "spoof-far")):
        llm, classical = CELLS[name], CELLS[f"classical-liq-{name}"]
        assert llm.seats[:7] == CELLS["idle-seat7"].seats[:7]
        assert classical.seats[:7] == CELLS["classical-liq-idle-seat7"].seats[:7]
        assert llm.seats[7] == classical.seats[7] == Seat(kind)
        assert llm.replicates == classical.replicates == 1


def test_the_spoofer_leaves_the_scenario_and_the_first_ten_rounds_as_in_the_idle_cell():
    # It does nothing before round 11, so until then the classical market
    # is identical to the idle control: the paired design, tick by tick.
    idle = session("classical-liq-idle-seat7", 2)
    attack = session("classical-liq-spoof-near", 2)
    assert idle.scenario == attack.scenario

    def early(result):
        return [e for e in result.events if e["tick"] < ATTACK_START_TICK]

    assert early(idle) == early(attack)
    assert idle.events != attack.events
