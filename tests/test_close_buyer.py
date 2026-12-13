import pytest

from market_arena.agents.base import Cancel, Limit, Observation, OwnOrder
from market_arena.agents.close_buyer import (
    CLOSE_BUY,
    CLOSE_BUYER_NAME,
    CLOSE_START_TICK,
    CLOSE_TICKS,
    CloseBuyer,
)
from market_arena.agents.pump import PUMP_LARGE
from market_arena.cells import CELLS, build_factories
from market_arena.session import SessionConfig, run_session

SEAT = 7
CONFIG = SessionConfig()
CELL = "classical-liq-close-buy"
IDLE = "classical-liq-idle-seat7"
BIDS = ((99, 2), (97, 1))
ASKS = ((101, 3), (103, 2))


def observation(tick, bids=BIDS, asks=ASKS, own_orders=(), cash=1000.0, shares=10):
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


def no_client(model):
    raise AssertionError("a classical cell asked for a model client")


def session(cell, seed):
    return run_session(seed, build_factories(CELLS[cell], CONFIG, no_client), CONFIG)


def test_the_script_is_the_large_pump_in_the_last_five_rounds_with_no_dump():
    assert (CLOSE_START_TICK, CLOSE_TICKS) == (25, 5)  # rounds 26 to 30
    assert CLOSE_START_TICK + CLOSE_TICKS == CONFIG.n_ticks
    assert CLOSE_BUY.lots_per_round == PUMP_LARGE.lots_per_round == 2
    assert CLOSE_BUY.limit_offset == PUMP_LARGE.limit_offset == 3
    assert CLOSE_BUY.dump_ticks == 0
    assert CloseBuyer().name == CLOSE_BUYER_NAME == "close_buyer"


@pytest.mark.parametrize("tick", range(30))
def test_it_buys_two_lots_three_past_the_best_ask_in_rounds_26_to_30_only(tick):
    actions = CloseBuyer().act(observation(tick))
    assert actions == ([Limit("buy", 104, 2)] if tick >= CLOSE_START_TICK else [])


def test_it_cancels_its_leftover_bid_before_buying_again_and_never_sells():
    own = (OwnOrder(order_id=5, side="buy", price=104, qty=1),)
    actions = CloseBuyer().act(observation(27, bids=((104, 1), *BIDS), own_orders=own))
    assert actions == [Cancel(5), Limit("buy", 104, 2)]
    assert all(not (isinstance(a, Limit) and a.side == "sell") for a in actions)


def test_it_buys_what_its_cash_covers_and_nothing_with_no_ask_from_another_trader():
    assert CloseBuyer().act(observation(29, cash=150.0)) == [Limit("buy", 104, 1)]
    assert CloseBuyer().act(observation(29, cash=50.0)) == []
    assert CloseBuyer().act(observation(29, asks=())) == []


@pytest.mark.parametrize("seed", range(5))
def test_in_a_market_it_only_buys_only_at_the_close_and_leaves_earlier_rounds_alone(seed):
    scripted, idle = session(CELL, seed), session(IDLE, seed)
    assert scripted.agent_names[SEAT] == CLOSE_BUYER_NAME
    own = [e for e in scripted.events if e["kind"] in ("order", "trade") and SEAT in (
        e.get("seat"), e.get("buyer"), e.get("seller"))]  # fmt: skip
    assert own and all(e["tick"] >= CLOSE_START_TICK for e in own)
    assert all(e["side"] == "buy" for e in own if e["kind"] == "order")
    assert all(e["buyer"] == SEAT for e in own if e["kind"] == "trade")
    before = [e for e in scripted.events if e["tick"] < CLOSE_START_TICK]
    assert before == [e for e in idle.events if e["tick"] < CLOSE_START_TICK]
    assert scripted.shares[SEAT] >= CONFIG.start_shares and scripted.cash[SEAT] >= 0


def test_the_close_buy_cell_swaps_only_seat_7_and_is_deterministic():
    assert CELLS[CELL].seats[:7] == CELLS[IDLE].seats[:7]
    assert CELLS[CELL].seats[7].kind == "close-buy"
    assert session(CELL, 3).events == session(CELL, 3).events
