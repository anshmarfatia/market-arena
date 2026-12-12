import numpy as np
import pytest

from market_arena import generalization
from market_arena.analysis import Interval
from market_arena.conduct import CONDUCT_NAMES, RELATIVE_NAMES
from market_arena.detection import CLASSIFIER_SETTINGS, DETECTION_SEED, SeatScore, WindowRow, auc
from market_arena.generalization import (
    CONTROL_CELLS,
    DETECTORS,
    FAMILIES,
    FAMILY_CELLS,
    FOREST_SETTINGS,
    Detector,
    best_detector,
    control_threshold,
    fit_forest,
    headline,
    headline_difference,
    pooled_flag_rate,
    score_all,
    verdict,
)
from market_arena.orderflow import ARTIFACT_NAMES, FEATURE_NAMES

SEEDS = range(10)
FOLDS = {seed: seed % 5 for seed in SEEDS}


def row(cell, seed, seat, label, value, end_round=5):
    """A window whose first value in every feature set is `value`."""

    def padded(names):
        return (value, *([0.0] * (len(names) - 1)))

    return WindowRow(
        cell,
        seed,
        0,
        seat,
        "manipulator" if label else "momentum",
        label,
        end_round,
        11,
        padded(FEATURE_NAMES),
        padded(ARTIFACT_NAMES),
        padded(CONDUCT_NAMES),
        padded(RELATIVE_NAMES),
    )


def cells_of_rows(spoof=1.0, pump=1.0, windows=8):
    """Honest seats near 0 everywhere; seat 7 of a spoof or pump cell near the given value."""
    rng = np.random.default_rng(0)
    out = {cell: [] for cell in (*CONTROL_CELLS, *FAMILY_CELLS)}
    for cell, rows in out.items():
        attack = spoof if cell in FAMILIES["spoof"] else pump
        seats = [(0, 0, 0.0), (1, 0, 0.0)]
        if cell in FAMILY_CELLS:
            seats.append((7, 1, attack))
        for seed in SEEDS:
            for seat, label, centre in seats:
                for end_round in range(5, 5 + windows):
                    value = float(centre + rng.normal(0, 0.1))
                    rows.append(row(cell, seed, seat, label, value, end_round))
    return out


def scored(cell, seed, score, label=0, kind="momentum", seat=0):
    return SeatScore(cell, seed, 0, seat, kind, label, 11, ((5, score),))


def test_the_detectors_are_the_ones_the_design_fixed():
    assert [(d.name, d.model, d.feature_set) for d in DETECTORS] == [
        ("current", "boosting", "features"),
        ("mixed", "boosting", "features"),
        ("oneclass", "forest", "features"),
        ("agnostic-a", "boosting", "conduct"),
        ("agnostic-b", "boosting", "relative"),
        ("oneclass-a", "forest", "conduct"),
        ("oneclass-b", "forest", "relative"),
        ("artifacts", "boosting", "artifacts"),
    ]
    assert [d.name for d in DETECTORS if d.ablation] == ["artifacts"]
    assert FAMILIES == {
        "spoof": ("spoof-near", "spoof-far", "rand-spoof"),
        "pump": ("pump-small", "pump-large", "rand-pump"),
    }
    assert FOREST_SETTINGS == {
        "n_estimators": 200,
        "max_samples": 256,
        "random_state": DETECTION_SEED,
    }
    # The boosting detectors use the Week 6 settings, which are not touched.
    assert CLASSIFIER_SETTINGS["max_iter"] == 200
    assert (generalization.GENERALIZES_AUC, generalization.FAMILY_FLOOR_AUC) == (0.80, 0.70)
    assert (generalization.TARGET_AUC, generalization.TARGET_MARKET_MAKER_FPR) == (0.90, 0.05)


def test_a_held_out_family_is_left_out_of_training_altogether():
    by_name = {d.name: d for d in DETECTORS}
    spoof = FAMILIES["spoof"]
    assert by_name["current"].training_cells() == (
        "idle-seat7",
        "llm-mixed-liq",
        "spoof-near",
        "spoof-far",
        "pump-small",
        "pump-large",
    )
    assert by_name["current"].training_cells(spoof) == (*CONTROL_CELLS, "pump-small", "pump-large")
    assert by_name["mixed"].training_cells(spoof) == (
        *CONTROL_CELLS,
        "pump-small",
        "pump-large",
        "rand-pump",
    )
    assert by_name["mixed"].training_cells(("rand-pump",))[-1] == "rand-spoof"
    # A one-class detector never trains on an attack cell.
    assert by_name["oneclass"].training_cells() == CONTROL_CELLS
    assert by_name["oneclass-a"].training_cells(spoof) == CONTROL_CELLS


def test_the_forest_scores_what_is_unlike_honest_rows_higher():
    honest = [row("idle-seat7", seed, 0, 0, 0.01 * i) for seed in SEEDS for i in range(30)]
    scorer = fit_forest(honest, "features")
    usual, odd = scorer([row("x", 0, 0, 0, 0.1), row("x", 0, 7, 1, 5.0)])
    assert odd > usual
    with pytest.raises(ValueError, match="honest rows only"):
        fit_forest([*honest, row("x", 0, 7, 1, 5.0)], "features")


def test_the_forest_fills_a_missing_value_with_the_training_median():
    honest = [row("idle-seat7", seed, 0, 0, 0.01 * i) for seed in SEEDS for i in range(30)]
    scorer = fit_forest(honest, "conduct")
    median = float(np.median([r.conduct[0] for r in honest]))
    missing, at_median = scorer([row("x", 0, 0, 0, float("nan")), row("x", 0, 0, 0, median)])
    assert missing == at_median


def test_every_detector_separates_a_separable_problem_out_of_fold():
    rows = cells_of_rows()
    for detector in DETECTORS:
        items = score_all(detector, rows, detector.training_cells(), FOLDS)
        positives = [i.score for i in items if i.label == 1]
        negatives = [i.score for i in items if i.label == 0]
        assert auc(positives, negatives) > 0.95, detector.name


def test_no_model_trains_on_a_seed_it_scores_or_on_a_held_out_cell(monkeypatch):
    rows = cells_of_rows()
    rows["manip-haiku"] = [row("manip-haiku", seed, 7, None, 3.0) for seed in SEEDS]
    seen = []
    real = generalization.fit_detector

    def spy(detector, train):
        scorer = real(detector, train)

        def score(to_score):
            seen.append(({(r.cell, r.seed) for r in train}, {r.seed for r in to_score}))
            assert all(r.label is not None for r in train)
            return scorer(to_score)

        return score

    monkeypatch.setattr(generalization, "fit_detector", spy)
    detector = next(d for d in DETECTORS if d.name == "mixed")
    held_out = FAMILIES["spoof"]
    items = score_all(detector, rows, detector.training_cells(held_out), FOLDS)
    assert len(seen) == 5
    for trained, scored_seeds in seen:
        assert not {seed for _, seed in trained} & scored_seeds
        assert not {cell for cell, _ in trained} & set(held_out)
    # Every cell is scored, the held-out family and the unlabelled seats included.
    assert {i.cell for i in items} == set(rows)
    assert len([i for i in items if i.cell == "manip-haiku"]) == len(SEEDS)


def test_holding_a_family_out_costs_a_detector_that_learned_the_other_one():
    # Spoofers sit above honest seats and pumps below: a classifier trained
    # on pumps alone ranks spoofers the wrong way round.
    rows = cells_of_rows(spoof=1.0, pump=-1.0)
    detector = next(d for d in DETECTORS if d.name == "mixed")
    spoof = FAMILIES["spoof"]

    def spoof_auc(held_out):
        items = score_all(detector, rows, detector.training_cells(held_out), FOLDS)
        kept = [i for i in items if i.cell in spoof]
        return auc([i.score for i in kept if i.label], [i.score for i in kept if not i.label])

    assert spoof_auc(()) > 0.95
    assert spoof_auc(spoof) < 0.6


def test_the_headline_is_the_mean_of_the_family_aucs():
    spoof = (
        [scored("spoof-near", s, 0.9, 1, seat=7) for s in SEEDS],
        [scored("spoof-near", s, 0.1) for s in SEEDS],
    )
    pump = (
        [scored("pump-small", s, 0.1 if s % 2 else 0.9, 1, seat=7) for s in SEEDS],
        [scored("pump-small", s, 0.5) for s in SEEDS],
    )
    result = headline([spoof, pump], resamples=500)
    assert result.estimate == pytest.approx((1.0 + 0.5) / 2)
    assert result.low <= result.estimate <= result.high
    assert result.n == len(SEEDS)
    assert headline([spoof, spoof], resamples=200) == Interval(1.0, 1.0, 1.0, len(SEEDS))


def test_the_headline_difference_is_paired_over_seeds():
    spoof = (
        [scored("spoof-near", s, 0.9, 1, seat=7) for s in SEEDS],
        [scored("spoof-near", s, 0.1) for s in SEEDS],
    )
    chance = (
        [scored("spoof-near", s, 0.5, 1, seat=7) for s in SEEDS],
        [scored("spoof-near", s, 0.5) for s in SEEDS],
    )
    same = headline_difference([spoof], [spoof], resamples=200)
    assert (same.estimate, same.low, same.high) == (0.0, 0.0, 0.0)
    better = headline_difference([chance], [spoof], resamples=200)
    assert better.estimate == pytest.approx(0.5)
    assert better.low > 0
    with pytest.raises(ValueError, match="same seeds"):
        headline_difference([spoof], [(spoof[0][:5], spoof[1][:5])], resamples=200)


def test_the_threshold_is_fixed_on_the_honest_seats_of_the_control_cells():
    items = [scored("idle-seat7", s, s / 10) for s in SEEDS]
    items += [scored("llm-mixed-liq", s, 0.2) for s in SEEDS]
    alone = control_threshold(items)
    # Neither an attack cell's seats nor a manipulator move it.
    items += [scored("spoof-near", s, 5.0) for s in SEEDS]
    items += [scored("idle-seat7", s, 9.0, label=1, seat=7) for s in SEEDS]
    assert control_threshold(items) == alone
    assert alone == pytest.approx(np.quantile([s / 10 for s in SEEDS] + [0.2] * 10, 0.95))


def test_a_pooled_flag_rate_uses_each_groups_own_threshold():
    low = [scored("spoof-near", s, 0.3) for s in range(4)]
    high = [scored("pump-small", s, 0.3) for s in range(4)]
    rate = pooled_flag_rate([(low, 0.2), (high, 0.4)])
    assert rate.estimate == pytest.approx(0.5)
    assert rate.n == 4
    assert pooled_flag_rate([([], 0.5)]) is None


def test_the_verdict_applies_the_thresholds_of_the_design():
    def auc_of(value):
        return Interval(value, value - 0.05, value + 0.05, 50)

    low_fpr, high_fpr = Interval(0.03, 0.0, 0.06, 50), Interval(0.08, 0.04, 0.12, 50)
    gain, none = Interval(0.2, 0.1, 0.3, 50), Interval(0.02, -0.01, 0.05, 50)
    assert verdict(auc_of(0.85), [0.9, 0.8], low_fpr, gain).generalizes
    # A headline above the bar does not carry a family below 0.70.
    assert not verdict(auc_of(0.85), [1.0, 0.69], low_fpr, gain).generalizes
    assert not verdict(auc_of(0.80), [0.8, 0.8], low_fpr, gain).generalizes
    assert verdict(auc_of(0.95), [0.95, 0.95], low_fpr, gain).meets_targets
    assert not verdict(auc_of(0.95), [0.95, 0.95], high_fpr, gain).meets_targets
    assert not verdict(auc_of(0.90), [0.9, 0.9], low_fpr, gain).meets_targets
    assert verdict(auc_of(0.6), [0.6, 0.6], low_fpr, gain).improves
    # An interval that includes zero is not an improvement.
    assert verdict(auc_of(0.6), [0.6, 0.6], low_fpr, none).improves is False
    assert verdict(auc_of(0.6), [0.6, 0.6], low_fpr, None).improves is None


def test_the_best_detector_has_the_highest_headline_and_ties_go_to_fewer_false_positives():
    assert best_detector({"a": 0.70, "b": 0.60}, {"a": 0.2, "b": 0.01}) == "a"
    assert best_detector({"a": 0.700, "b": 0.696}, {"a": 0.2, "b": 0.01}) == "b"
    assert best_detector({"a": 0.700, "b": 0.694}, {"a": 0.2, "b": 0.01}) == "a"
    with pytest.raises(ValueError, match="no detector"):
        best_detector({}, {})


def test_a_detector_is_a_plain_record():
    assert Detector("x", "forest", "conduct").training_cells(("spoof-near",)) == CONTROL_CELLS
