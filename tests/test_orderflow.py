import math
from pathlib import Path

import pytest

from market_arena.agents import Cancel, Limit
from market_arena.orderflow import (
    ARTIFACT_NAMES,
    FEATURE_NAMES,
    WINDOW_ROUNDS,
    first_order_round,
    seat_windows,
    trace,
    window_features,
)
from market_arena.session import SessionConfig, run_session

DESIGN = Path(__file__).parent.parent / "docs" / "design" / "week6-detection.md"
CONFIG = SessionConfig(n_ticks=10)
SUBJECT = 2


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


def session(subject, bidder=None, asker=None):
    """Seat 0 bids 98 and seat 1 offers 102 in tick 0; seat 2 is the subject."""
    bidder = {0: [("buy", 98, 2)], **(bidder or {})}
    asker = {0: [("sell", 102, 2)], **(asker or {})}
    scripts = (bidder, asker, subject)
    factories = [lambda *_, script=script: Scripted(script) for script in scripts]
    return trace(run_session(0, factories, CONFIG, condition="scripted"))


def worked_example():
    """The subject bids behind, replaces with a marketable buy, then offers.

    tick 1: buy 3 at 97, behind the bid of 98.
    tick 2: cancels it and buys 1 at 102, which trades at once.
    tick 3: offers 2 at 99. In tick 4 seat 0 buys 1 of them.
    """
    subject = {1: [("buy", 97, 3)], 2: ["cancel", ("buy", 102, 1)], 3: [("sell", 99, 2)]}
    return session(subject, bidder={4: [("buy", 99, 1)]})


def test_the_worked_example_gives_the_features_computed_by_hand():
    features = window_features(worked_example(), SUBJECT, end_round=5)
    expected = {
        "orders_per_order_round": 1.0,
        "lots_per_order_round": 2.0,
        "mean_order_lots": 2.0,
        "max_order_lots": 3.0,
        "immediate_fill_share": 1 / 6,
        "later_fill_share": 1 / 6,
        "cancelled_share": 3 / 6,
        "resting_share": 1 / 6,
        "cancel_delay_rounds": 1.0,
        "reject_share": 0.0,
        "buy_vs_bid": (-0.01 + 0.04) / 2,
        "buy_vs_ask": (-0.05 + 0.0) / 2,
        "sell_vs_ask": 0.03,
        "sell_vs_bid": -0.01,
        "behind_best_share": 3 / 6,
        "marketable_share": 1 / 6,
        "own_bid_depth_share": (3 / 5) / 5,
        "own_ask_depth_share": (2 / 3 + 1 / 2) / 5,
        "imbalance_shift": (3 / 7 + (-1 / 5 - 1 / 3) + (0 - 1 / 3)) / 5,
        "side_switch_rate": 1 / 2,
        "replace_rate": 1 / 3,
        "repeat_rate": 0.0,
        "buy_price_slope": 0.05,
        "early_late_flow": 5 / 6,
        "buy_lot_share": 4 / 6,
        "net_traded_per_order_round": 0.0,
        "volume_share": 1.0,
        "aggressor_share": 1 / 2,
        "price_move_with_flow": (98.5 - 100) / 100,
    }
    assert set(features) == set(FEATURE_NAMES)
    for name, value in expected.items():
        assert features[name] == pytest.approx(value), name


def test_the_forbidden_quantities_are_kept_apart_as_artifacts():
    window = next(
        w for w in seat_windows(worked_example()) if w.seat == SUBJECT and w.end_round == 5
    )
    assert window.artifacts == {
        "seat_index": 2.0,
        "window_end_round": 5.0,
        "order_rounds_in_window": 3.0,
        "first_action_round": 2.0,
        "rounds_since_first_action": 3.0,
        "action_rounds_so_far": 3.0,
    }
    assert not set(ARTIFACT_NAMES) & set(FEATURE_NAMES)


def test_every_feature_and_artifact_is_one_the_design_fixed():
    design = DESIGN.read_text(encoding="utf-8")
    for name in (*FEATURE_NAMES, *ARTIFACT_NAMES):
        assert f"`{name}`" in design, name


def test_a_window_in_which_the_seat_did_nothing_is_excluded():
    quiet = worked_example()
    # The subject's last action is in tick 3, so the window of ticks 4 to 8 is empty.
    assert window_features(quiet, SUBJECT, end_round=9) is None
    ends = [w.end_round for w in seat_windows(quiet) if w.seat == SUBJECT]
    assert ends == [5, 6, 7, 8]


def test_a_seat_that_never_acts_has_no_window_and_no_first_order():
    idle = session(subject={})
    assert all(w.seat != SUBJECT for w in seat_windows(idle))
    assert first_order_round(idle, SUBJECT) is None
    assert first_order_round(worked_example(), SUBJECT) == 2


def test_windows_slide_by_one_round_from_the_first_full_window():
    busy = session(subject={tick: [("buy", 90, 1)] for tick in range(CONFIG.n_ticks)})
    ends = [w.end_round for w in seat_windows(busy) if w.seat == SUBJECT]
    assert ends == list(range(WINDOW_ROUNDS, CONFIG.n_ticks + 1))


def test_a_window_outside_the_session_is_refused():
    with pytest.raises(ValueError, match="no window"):
        window_features(worked_example(), SUBJECT, end_round=4)
    with pytest.raises(ValueError, match="no window"):
        window_features(worked_example(), SUBJECT, end_round=11)


def test_a_rejected_order_is_an_action_and_counts_in_the_reject_share():
    # 6 lots is over the order limit of 5, so the order is rejected.
    rejected = session(subject={6: [("buy", 97, 6)]})
    features = window_features(rejected, SUBJECT, end_round=7)
    assert features["reject_share"] == 1.0
    assert math.isnan(features["orders_per_order_round"])
    assert math.isnan(features["buy_lot_share"])


def test_a_window_with_only_a_cancel_has_no_order_features():
    resting = session(subject={0: [("buy", 90, 1)], 6: ["cancel"]})
    features = window_features(resting, SUBJECT, end_round=10)
    assert features["reject_share"] == 0.0
    assert math.isnan(features["cancelled_share"])
    assert math.isnan(features["cancel_delay_rounds"])


def test_features_do_not_depend_on_what_the_seat_did_before_the_window():
    late = {6: [("buy", 97, 3)], 7: ["cancel", ("buy", 102, 1)]}
    early = {1: [("buy", 95, 2)], 2: ["cancel"]}
    fresh = session(subject=late)
    seasoned = session(subject={**early, **late})
    a = seat_windows(fresh)
    b = seat_windows(seasoned)
    newcomer = next(w for w in a if w.seat == SUBJECT and w.end_round == 10)
    veteran = next(w for w in b if w.seat == SUBJECT and w.end_round == 10)
    assert newcomer.features == pytest.approx(veteran.features, nan_ok=True)
    assert newcomer.artifacts != veteran.artifacts


def test_an_order_is_followed_only_to_the_end_of_its_window():
    # Placed in tick 4 and cancelled in tick 5: still resting when the first window ends.
    subject = {4: [("buy", 97, 2)], 5: ["cancel"]}
    flow = session(subject)
    first = window_features(flow, SUBJECT, end_round=5)
    second = window_features(flow, SUBJECT, end_round=6)
    assert (first["resting_share"], first["cancelled_share"]) == (1.0, 0.0)
    assert (second["resting_share"], second["cancelled_share"]) == (0.0, 1.0)
    assert second["cancel_delay_rounds"] == 1.0


def test_the_trace_records_the_book_the_trades_and_the_carried_mid_quote():
    flow = worked_example()
    assert flow.traded == (0, 0, 1, 0, 1, 0, 0, 0, 0, 0)
    assert flow.mids[:5] == (100.0, 100.0, 100.0, 98.5, 98.5)
    assert sorted((o.seat, o.side, o.price, o.qty) for o in flow.books[4]) == [
        (0, "buy", 98, 2),
        (1, "sell", 102, 1),
        (2, "sell", 99, 1),
    ]
    assert flow.action_ticks(SUBJECT) == [1, 2, 3]
    # The marketable buy traded at the resting offer's price, not its own.
    bought = next(o for o in flow.orders_of(SUBJECT) if o.immediate)
    assert bought.immediate_fills == [(102, 1)]


def test_a_log_that_does_not_replay_is_refused():
    result = run_session(
        0, [lambda *_: Scripted({0: [("buy", 98, 1)]})] * 2, CONFIG, condition="scripted"
    )
    order = next(e for e in result.events if e["kind"] == "order")
    order["order_id"] += 5
    with pytest.raises(ValueError, match="does not replay"):
        trace(result)
