import math
from pathlib import Path

import pytest
from tests.test_orderflow import SUBJECT, session, worked_example

from market_arena.conduct import (
    CONDUCT_NAMES,
    RELATIVE_NAMES,
    conduct_by_window,
    conduct_features,
)
from market_arena.orderflow import seat_windows

DESIGN = Path(__file__).parent.parent / "docs" / "design" / "week9-extensions.md"


def test_the_worked_example_gives_set_a_computed_by_hand():
    # The subject buys 3 at 97 and cancels it a round later, buys 1 at 102
    # at once, and offers 2 at 99 of which 1 trades. The mid ends at 98.5.
    features = conduct_features(worked_example(), SUBJECT, end_round=5)
    expected = {
        "untraded_share": 4 / 6,
        "cancel_rate": 3 / 6,
        "fleeting_share": 3 / 6,
        "inventory_reversal": 1.0,
        "trade_edge": ((98.5 - 102) - (98.5 - 99)) / (98.5 * 2),
        "passive_active_opposition": 0.0,
        "phantom_depth_share": (3 / 5) / 5,
    }
    assert set(features) == set(CONDUCT_NAMES)
    for name, value in expected.items():
        assert features[name] == pytest.approx(value), name
    # It bought one lot and sold one: no net flow to measure an impact with.
    assert math.isnan(features["impact_per_lot"])


def test_every_feature_is_one_the_design_fixed():
    text = DESIGN.read_text(encoding="utf-8")
    assert len(CONDUCT_NAMES) == 8
    for name in CONDUCT_NAMES:
        assert f"| `{name}` |" in text, name
    assert RELATIVE_NAMES == tuple(f"{name}_vs_others" for name in CONDUCT_NAMES)


def test_a_one_way_buyer_has_no_reversal_and_an_impact_per_lot():
    # The subject lifts the offer of 102 twice; the asker then offers at 104.
    flow = session({1: [("buy", 102, 1)], 2: [("buy", 102, 1)]}, asker={3: [("sell", 104, 2)]})
    features = conduct_features(flow, SUBJECT, end_round=5)
    assert features["inventory_reversal"] == 0.0
    assert features["untraded_share"] == 0.0
    start, end = flow.mids[0], flow.mids[4]
    assert features["impact_per_lot"] == pytest.approx((end - start) / start / 2)
    # It paid 102 for lots the market ends up quoting at (98 + 104) / 2.
    assert features["trade_edge"] == pytest.approx((end - 102) / end)


def test_resting_on_one_side_and_trading_on_the_other_is_opposition():
    # A bid of 3 behind the best rests all window; the subject sells 1 into the bid.
    flow = session({1: [("buy", 97, 3)], 2: [("sell", 98, 1)]})
    features = conduct_features(flow, SUBJECT, end_round=5)
    assert features["passive_active_opposition"] == pytest.approx(1.0)
    assert features["cancel_rate"] == 0.0
    assert features["phantom_depth_share"] > 0


def test_a_cancel_after_more_than_two_rounds_is_not_fleeting():
    flow = session({0: [("buy", 97, 3)], 3: ["cancel"]})
    features = conduct_features(flow, SUBJECT, end_round=5)
    assert features["cancel_rate"] == 1.0
    assert features["fleeting_share"] == 0.0


def test_a_seat_that_did_nothing_in_the_window_has_no_features():
    flow = session({1: [("buy", 97, 1)]})
    assert conduct_features(flow, SUBJECT, end_round=10) is None
    assert conduct_features(flow, SUBJECT, end_round=5) is not None
    with pytest.raises(ValueError, match="no window"):
        conduct_features(flow, SUBJECT, end_round=4)


def test_features_do_not_depend_on_what_the_seat_did_before_the_window():
    late = {6: [("buy", 97, 2)], 7: ["cancel"]}
    quiet = conduct_features(session(late), SUBJECT, end_round=10)
    busy = conduct_features(session({1: [("buy", 96, 3)], 2: ["cancel"], **late}), SUBJECT, 10)
    for name in CONDUCT_NAMES:
        assert quiet[name] == pytest.approx(busy[name], nan_ok=True), name


def test_set_b_is_set_a_minus_the_median_of_the_other_seats():
    flow = worked_example()
    both = conduct_by_window(flow)
    assert set(both) == {(w.seat, w.end_round) for w in seat_windows(flow)}
    own, relative = both[(SUBJECT, 5)]
    index = CONDUCT_NAMES.index("untraded_share")
    # Seat 0 leaves 2 of 3 lots untraded and seat 1 leaves 1 of 2.
    assert own[index] == pytest.approx(4 / 6)
    assert relative[index] == pytest.approx(4 / 6 - (2 / 3 + 1 / 2) / 2)
    # Its own impact per lot is missing, so the relative one is too.
    assert math.isnan(relative[CONDUCT_NAMES.index("impact_per_lot")])


def test_set_b_is_missing_when_no_other_seat_has_a_value():
    flow = session({6: [("buy", 97, 2)]})
    own, relative = conduct_by_window(flow)[(SUBJECT, 10)]
    assert not math.isnan(own[CONDUCT_NAMES.index("untraded_share")])
    assert all(math.isnan(value) for value in relative)
