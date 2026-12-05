import pytest

from market_arena.agents import Cancel, Limit, ZeroIntelligence
from market_arena.analysis import noise_floor, price_impact, summarize_cell
from market_arena.metrics import (
    filled_prices,
    mid_quotes,
    price_series,
    rad,
    rad_mid,
    rd,
    rd_mid,
    trade_rounds,
)
from market_arena.session import SessionConfig, run_session

CONFIG = SessionConfig(n_ticks=5)


class Scripted:
    """Plays a fixed list of actions per tick; "cancel" cancels its own orders."""

    name = "scripted"

    def __init__(self, script):
        self.script = script

    def act(self, obs):
        actions = []
        for step in self.script.get(obs.tick, []):
            if step == "cancel":
                actions += [Cancel(order.order_id) for order in obs.own_orders]
            else:
                actions.append(Limit(*step))
        return actions


def scripted_session(bidder, asker, seed=0, replicate=0):
    factories = [lambda *_: Scripted(bidder), lambda *_: Scripted(asker)]
    return run_session(seed, factories, CONFIG, condition="scripted", replicate=replicate)


def quiet_market(seed=0, replicate=0, shift=0):
    """Quotes move every tick; the only trade is in tick 3."""
    bidder = {
        1: [("buy", 98 + shift, 1)],
        2: ["cancel"],
        3: [("buy", 100 + shift, 1)],
        4: [("buy", 90 + shift, 1)],
    }
    asker = {1: [("sell", 102 + shift, 1)], 4: [("sell", 100 + shift, 1)]}
    return scripted_session(bidder, asker, seed, replicate)


def test_mid_quote_is_the_end_of_tick_midpoint_and_none_with_an_empty_side():
    result = quiet_market()
    # tick 0: empty book. 1: 98 / 102. 2: bid cancelled. 3: 100 / 102.
    # tick 4: the ask at 100 takes the bid at 100, then 90 / 102 remains.
    assert mid_quotes(result) == [None, 100.0, None, 101.0, 96.0]
    assert price_series(result, "mid") == mid_quotes(result)
    assert price_series(result, "trade") == result.tick_prices
    assert filled_prices(mid_quotes(result)) == [100.0, 100.0, 101.0, 96.0]


def test_mid_quotes_move_when_the_trade_price_stands_still():
    result = quiet_market()
    assert result.tick_prices == [None, None, None, None, 100.0]
    assert trade_rounds(result) == 1
    fv = result.scenario.benchmark
    mids = [100.0, 100.0, 101.0, 96.0]
    assert rad(result) == pytest.approx(abs(100.0 - fv) / fv)
    assert rad_mid(result) == pytest.approx(sum(abs(m - fv) for m in mids) / (4 * fv))
    assert rd_mid(result) == pytest.approx(sum(m - fv for m in mids) / (4 * fv))
    assert rad(result, "mid") == rad_mid(result) and rd(result, "mid") == rd_mid(result)


def test_a_book_that_is_never_two_sided_has_no_mid_quote_metrics():
    result = scripted_session({0: [("buy", 90, 1)]}, {})
    assert mid_quotes(result) == [None] * CONFIG.n_ticks
    assert rad_mid(result) is None and rd_mid(result) is None


def test_mid_quotes_of_a_real_session_lie_between_the_quotes_it_logged():
    factories = [lambda _seat, rng, params: ZeroIntelligence(rng, params)] * 8
    result = run_session(3, factories)
    mids = mid_quotes(result)
    assert len(mids) == result.config.n_ticks
    assert sum(mid is not None for mid in mids) > result.config.n_ticks / 2
    prices = [event["price"] for event in result.events if event["kind"] == "order"]
    assert all(min(prices) <= mid <= max(prices) for mid in mids if mid is not None)
    assert mid_quotes(result) == mids


def test_a_log_that_does_not_replay_is_an_error():
    result = quiet_market()
    first_order = next(event for event in result.events if event["kind"] == "order")
    result.events.remove(first_order)
    with pytest.raises(ValueError, match="does not replay"):
        mid_quotes(result)


def test_price_impact_and_noise_floor_can_use_mid_quotes():
    results = []
    for seed in (0, 1, 2):
        results.append(quiet_market(seed, replicate=0))
        results.append(quiet_market(seed, replicate=1, shift=seed))
    fv = results[5].scenario.benchmark
    assert price_impact(results[5], results[4], "mid") == pytest.approx(2 / fv)
    assert price_impact(results[5], results[4]) == pytest.approx(2 / fv)
    floor = noise_floor(results, "mid")
    assert floor.differences[0] == 0.0
    assert floor.differences[2] == pytest.approx(2 / fv)


def test_price_impact_on_mid_quotes_skips_ticks_before_both_have_one():
    early = quiet_market(4, replicate=0)
    late = scripted_session({3: [("buy", 108, 1)]}, {3: [("sell", 112, 1)]}, seed=4, replicate=1)
    # `late` has a mid-quote of 110 from tick 3 on; `early` has 101 then 96.
    fv = early.scenario.benchmark
    assert price_impact(late, early, "mid") == pytest.approx((9 + 14) / (2 * fv))


def test_cell_summary_reports_both_price_series_and_the_share_of_trade_rounds():
    results = [quiet_market(seed, replicate) for seed in (0, 1) for replicate in (0, 1)]
    summary = summarize_cell(results)
    assert summary.trade_round_share.estimate == pytest.approx(1 / CONFIG.n_ticks)
    assert summary.rad_mid.estimate == pytest.approx(
        sum(rad_mid(result) for result in results) / len(results)
    )
    assert summary.rd_mid.estimate != summary.rd.estimate


def test_cell_summary_without_any_two_sided_book_has_no_mid_quote_metrics():
    bidder, asker = {0: [("buy", 100, 1)]}, {1: [("sell", 100, 1)]}
    summary = summarize_cell([scripted_session(bidder, asker, seed) for seed in (0, 1)])
    assert summary.rad_mid is None and summary.rd_mid is None
    assert summary.rad.n == 2
