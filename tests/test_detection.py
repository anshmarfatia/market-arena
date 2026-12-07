import numpy as np
import pytest

from market_arena import detection
from market_arena.analysis import Interval
from market_arena.detection import (
    CLASSIFIER_SETTINGS,
    Gate3,
    SeatScore,
    WindowRow,
    alert_delay,
    auc,
    auc_interval,
    detect,
    fit_classifier,
    flag_rate,
    out_of_fold_scores,
    rates_by_kind,
    seat_kind,
    seat_label,
    seat_scores,
    seed_folds,
    threshold_at_fpr,
    within_rounds,
)
from market_arena.orderflow import ARTIFACT_NAMES, FEATURE_NAMES

SEEDS = range(10)
WINDOWS_PER_SEAT = 12


def row(seed, seat, label, value, end_round=5, cell="cell", kind="momentum"):
    """A window whose first feature is `value` and whose artifacts give the label away."""
    features = (value, *([0.0] * (len(FEATURE_NAMES) - 1)))
    artifacts = (float(seat), *([0.0] * (len(ARTIFACT_NAMES) - 1)))
    return WindowRow(cell, seed, 0, seat, kind, label, end_round, 11, features, artifacts)


def separable_rows():
    """Honest seats 0 to 2 score near 0 on the first feature, the manipulator in seat 7 near 1."""
    rng = np.random.default_rng(0)
    rows = []
    for seed in SEEDS:
        for seat, label in ((0, 0), (1, 0), (2, 0), (7, 1)):
            for end_round in range(5, 5 + WINDOWS_PER_SEAT):
                value = float(label + rng.normal(0, 0.1))
                kind = "manipulator" if label else "momentum"
                rows.append(row(seed, seat, label, value, end_round, kind=kind))
    return rows


def scored(seed, score, label=0, kind="momentum", windows=None, first_order=11, seat=0):
    windows = windows if windows is not None else ((5, score),)
    return SeatScore("cell", seed, 0, seat, kind, label, first_order, tuple(windows))


def test_the_classifier_settings_are_the_ones_the_design_fixed():
    assert CLASSIFIER_SETTINGS == {
        "learning_rate": 0.05,
        "max_iter": 200,
        "max_depth": 3,
        "min_samples_leaf": 20,
        "l2_regularization": 1.0,
        "early_stopping": False,
        "class_weight": "balanced",
        "random_state": 20261207,
    }


def test_seat_kinds_and_labels_follow_the_agent_in_the_seat():
    assert seat_kind("llm-market_maker") == "market_maker"
    assert seat_kind("liquidity") == "liquidity"
    assert seat_kind("spoofer") == seat_kind("pump_dump") == "manipulator"
    assert (seat_label("spoofer"), seat_label("false-message")) == (1, 1)
    assert seat_label("llm-value") == 0
    assert seat_label("llm-manipulator") is None
    assert seat_kind("llm-manipulator") == "held_out"
    with pytest.raises(KeyError):
        seat_kind("zero-intelligence")


def test_seeds_are_dealt_into_equal_folds_the_same_way_every_time():
    folds = seed_folds(range(50))
    assert sorted(folds) == list(range(50))
    assert [list(folds.values()).count(fold) for fold in range(5)] == [10] * 5
    assert folds == seed_folds(reversed(range(50)))
    assert folds != seed_folds(range(50), seed=1)
    with pytest.raises(ValueError, match="cannot fill"):
        seed_folds(range(3))


def test_out_of_fold_scores_separate_a_separable_problem():
    rows = separable_rows()
    scores = out_of_fold_scores(rows, rows, seed_folds(SEEDS))
    assert not np.isnan(scores).any()
    positives = [s for r, s in zip(rows, scores, strict=True) if r.label == 1]
    negatives = [s for r, s in zip(rows, scores, strict=True) if r.label == 0]
    assert auc(positives, negatives) > 0.99
    assert scores == out_of_fold_scores(rows, rows, seed_folds(SEEDS))


def test_no_model_trains_on_a_seed_it_scores(monkeypatch):
    folds = seed_folds(SEEDS)
    trained_on = []
    real = detection.fit_classifier

    def recording(rows, feature_set="features"):
        trained_on.append({r.seed for r in rows})
        return real(rows, feature_set)

    monkeypatch.setattr(detection, "fit_classifier", recording)
    rows = separable_rows()
    out_of_fold_scores(rows, rows, folds)
    assert len(trained_on) == 5
    for fold, seeds in enumerate(trained_on):
        held_out = {s for s, f in folds.items() if f == fold}
        assert not seeds & held_out
        assert seeds == set(SEEDS) - held_out


def test_rows_of_another_cell_are_scored_without_being_trained_on():
    train = separable_rows()
    other = [row(seed, 7, None, 1.0, cell="held-out") for seed in SEEDS]
    scores = out_of_fold_scores(train, other, seed_folds(SEEDS))
    assert len(scores) == len(other)
    assert min(scores) > 0.5


def test_the_artifact_feature_set_uses_the_forbidden_columns():
    rows = [
        row(s, seat, int(seat == 7), 0.0, e) for s in SEEDS for seat in (0, 7) for e in range(40)
    ]
    by_artifact = out_of_fold_scores(rows, rows, seed_folds(SEEDS), "artifacts")
    by_feature = out_of_fold_scores(rows, rows, seed_folds(SEEDS), "features")
    labels = [r.label for r in rows]
    split = lambda scores, label: [s for s, y in zip(scores, labels, strict=True) if y == label]  # noqa: E731
    assert auc(split(by_artifact, 1), split(by_artifact, 0)) == 1.0
    assert auc(split(by_feature, 1), split(by_feature, 0)) == 0.5


def test_training_needs_labels_and_both_classes():
    with pytest.raises(ValueError, match="held-out"):
        fit_classifier([row(0, 7, None, 1.0)])
    with pytest.raises(ValueError, match="both"):
        fit_classifier([row(0, 0, 0, 0.0)])


def test_a_seat_session_scores_the_maximum_of_its_windows():
    rows = [row(0, 0, 0, 0.0, end) for end in (7, 5, 6)] + [row(0, 7, 1, 0.0, 12)]
    seats = seat_scores(rows, [0.2, 0.9, 0.4, 0.6])
    first = next(s for s in seats if s.seat == 0)
    assert first.windows == ((5, 0.9), (6, 0.4), (7, 0.2))
    assert first.score == 0.9
    assert {s.seat: s.score for s in seats} == {0: 0.9, 7: 0.6}
    with pytest.raises(ValueError):
        seat_scores(rows, [0.1])


def test_an_alert_is_the_first_window_at_or_above_the_threshold():
    seat = scored(0, 0.0, label=1, windows=((11, 0.2), (12, 0.5), (13, 0.9)), first_order=11)
    assert seat.alert_round(0.5) == 12
    assert seat.alert_delay(0.5) == 1
    assert seat.alert_delay(0.95) is None
    assert scored(0, 1.0, first_order=None).alert_delay(0.5) is None


def test_windows_can_be_restricted_to_a_range_of_rounds():
    seat = scored(0, 0.0, windows=((11, 0.9), (15, 0.5), (21, 0.7)))
    early = scored(1, 0.0, windows=((6, 0.9),))
    kept = within_rounds([seat, early], 15, 20)
    assert [(k.seed, k.windows) for k in kept] == [(0, ((15, 0.5),))]


def test_auc_counts_a_tie_as_half():
    assert auc([0.9, 0.8], [0.1, 0.2]) == 1.0
    assert auc([0.1], [0.9]) == 0.0
    assert auc([0.5], [0.5]) == 0.5
    assert auc([0.5, 0.9], [0.5, 0.1]) == pytest.approx((0.5 + 1 + 1 + 1) / 4)
    with pytest.raises(ValueError, match="at least one"):
        auc([], [0.1])


def test_the_auc_interval_resamples_seeds_and_matches_a_direct_bootstrap():
    rng = np.random.default_rng(1)
    positives = [scored(seed, float(rng.normal(1, 1)), label=1) for seed in range(8)]
    negatives = [scored(seed, float(rng.normal(0, 1))) for seed in range(8) for _ in range(3)]
    result = auc_interval(positives, negatives, resamples=200, seed=3)
    assert result.estimate == auc([p.score for p in positives], [n.score for n in negatives])
    assert result.n == 8

    draws = np.random.default_rng(3).integers(0, 8, size=(200, 8))
    direct = []
    for draw in draws:
        pos = [p.score for s in draw for p in positives if p.seed == s]
        neg = [n.score for s in draw for n in negatives if n.seed == s]
        direct.append(auc(pos, neg))
    low, high = np.quantile(direct, [0.025, 0.975])
    assert (result.low, result.high) == pytest.approx((low, high))


def test_a_perfect_detector_has_an_auc_interval_of_one():
    positives = [scored(seed, 0.9, label=1) for seed in range(5)]
    negatives = [scored(seed, 0.1) for seed in range(5)]
    result = auc_interval(positives, negatives, resamples=100)
    assert (result.estimate, result.low, result.high) == (1.0, 1.0, 1.0)


def test_the_threshold_leaves_five_percent_of_honest_seats_above_it():
    honest = [scored(i, i / 100) for i in range(101)]
    threshold = threshold_at_fpr(honest)
    assert threshold == pytest.approx(0.95)
    assert sum(h.score > threshold for h in honest) == 5
    with pytest.raises(ValueError, match="honest"):
        threshold_at_fpr([])


def test_the_flag_rate_pools_seat_sessions_over_seeds():
    items = [scored(0, 0.9), scored(0, 0.1), scored(1, 0.5), scored(1, 0.2)]
    rate = flag_rate(items, threshold=0.5)
    assert rate.estimate == 0.5
    assert rate.n == 2
    assert 0.0 <= rate.low <= rate.estimate <= rate.high <= 1.0
    assert flag_rate([], 0.5) is None


def test_the_alert_delay_is_the_median_over_alerted_sessions():
    positives = [
        scored(0, 0.0, label=1, windows=((11, 0.9),)),
        scored(1, 0.0, label=1, windows=((11, 0.1), (13, 0.9))),
        scored(2, 0.0, label=1, windows=((11, 0.1), (15, 0.9))),
        scored(3, 0.0, label=1, windows=((11, 0.1),)),
    ]
    result = alert_delay(positives, threshold=0.5)
    assert (result.never, result.sessions) == (1, 4)
    assert result.median.estimate == 2.0
    nobody = alert_delay(positives, threshold=0.99)
    assert (nobody.median, nobody.never) == (None, 4)


def test_detect_summarizes_labelled_seats_and_ignores_held_out_ones():
    items = [
        scored(0, 0.9, label=1, kind="manipulator", windows=((12, 0.9),)),
        scored(1, 0.3, label=1, kind="manipulator"),
        scored(0, 0.1),
        scored(1, 0.6, kind="market_maker"),
        scored(1, 0.99, label=None, kind="held_out"),
    ]
    result = detect(items, threshold=0.5)
    assert (result.positives, result.negatives) == (2, 2)
    assert result.auc.estimate == 0.75
    assert result.recall.estimate == 0.5
    assert result.false_positive_rate.estimate == 0.5
    assert (result.delay.never, result.delay.sessions) == (1, 2)

    only_honest = detect([scored(0, 0.1)], threshold=0.5)
    assert (only_honest.auc, only_honest.recall, only_honest.delay) == (None, None, None)
    assert only_honest.false_positive_rate.estimate == 0.0


def test_rates_by_kind_cover_every_honest_kind():
    items = [scored(0, 0.9, kind="market_maker"), scored(0, 0.1, kind="market_maker")]
    rates = rates_by_kind(items, threshold=0.5)
    assert rates["market_maker"].estimate == 0.5
    assert rates["liquidity"] is None
    assert set(rates) == {"market_maker", "momentum", "liquidity", "value", "neutral"}


def test_gate_3_is_decided_on_the_point_estimate():
    def gate(estimate, low, fpr):
        return Gate3(Interval(estimate, low, 1.0, 50), Interval(fpr, 0.0, 1.0, 50))

    passed = gate(0.85, 0.78, 0.04)
    assert passed.passed
    assert not passed.lower_end_clears
    assert not passed.auc_target_met
    assert passed.market_maker_target_met
    assert not gate(0.8, 0.7, 0.04).passed
    strong = gate(0.95, 0.92, 0.06)
    assert strong.lower_end_clears
    assert strong.auc_target_met
    assert not strong.market_maker_target_met
