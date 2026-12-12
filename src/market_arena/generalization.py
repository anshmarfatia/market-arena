"""Detection of an attack family not seen in training (Week 9, Part A).

Everything here follows `docs/design/week9-extensions.md`, sections 2 to
4, fixed before anything was fitted.

- **Families.** An attack type is a family of cells: `spoof` and `pump`
  (`FAMILIES`). The headline of a detector is the mean of its two
  leave-one-family-out AUCs (`headline`).
- **Detectors.** Seven, none tuned (`DETECTORS`): the Week 6 classifier
  as it is, the same trained on the randomized cells too, an isolation
  forest fitted on honest sessions only, and both models on the two
  conduct feature sets of `market_arena.conduct`. An eighth entry is the
  artifact ablation, which is reported beside the result and is never a
  candidate for the best detector.
- **Splits.** `score_all` fits a detector per fold on its training cells
  and scores every row with the model that did not see its seed.
- **Threshold.** The 95th percentile of a fitted model's out-of-fold
  scores on the honest seat-sessions of the control cells
  (`control_threshold`).

The models need scikit-learn, the optional `analysis` extra. It is
imported only when a model is fitted.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Literal

import numpy as np
from numpy.typing import NDArray

from market_arena.analysis import (
    BOOTSTRAP_RESAMPLES,
    BOOTSTRAP_SEED,
    CONFIDENCE,
    Interval,
    ratio_interval,
)
from market_arena.cells import ATTACK_CELLS, IDLE_CELL, RANDOMIZED_CELLS
from market_arena.detection import (
    DETECTION_SEED,
    FeatureSet,
    SeatScore,
    WindowRow,
    auc,
    auc_resamples,
    fit_classifier,
    matrix,
    seat_scores,
    threshold_at_fpr,
)

HONEST_CELL = "llm-mixed-liq"
# The honest markets: what a one-class detector is fitted on, and where
# every detector's threshold is fixed.
CONTROL_CELLS: tuple[str, ...] = (IDLE_CELL, HONEST_CELL)
FAMILIES: Mapping[str, tuple[str, ...]] = {
    "spoof": ("spoof-near", "spoof-far", "rand-spoof"),
    "pump": ("pump-small", "pump-large", "rand-pump"),
}
FAMILY_CELLS: tuple[str, ...] = tuple(cell for cells in FAMILIES.values() for cell in cells)
SCRIPTED_CELLS: tuple[str, ...] = tuple(ATTACK_CELLS)
MIXED_CELLS: tuple[str, ...] = (*ATTACK_CELLS, *RANDOMIZED_CELLS)

# The thresholds of the design, section 4.
GENERALIZES_AUC = 0.80
FAMILY_FLOOR_AUC = 0.70
TARGET_AUC = 0.90
TARGET_MARKET_MAKER_FPR = 0.05
# Headlines closer than this are a tie, settled by the false-positive rate.
BEST_TIE = 0.005

# The isolation forest's settings, fixed in the design and not tuned.
FOREST_SETTINGS: Mapping[str, Any] = {
    "n_estimators": 200,
    "max_samples": 256,
    "random_state": DETECTION_SEED,
}

Model = Literal["boosting", "forest"]
Scorer = Callable[[Sequence[WindowRow]], NDArray[np.float64]]


@dataclass(frozen=True)
class Detector:
    """One detector of the comparison.

    `attack_cells` are the cells whose seat 7 it may train on; a forest
    trains on none. `ablation` marks the artifact ablation.
    """

    name: str
    model: Model
    feature_set: FeatureSet
    attack_cells: tuple[str, ...] = ()
    ablation: bool = False

    def training_cells(self, held_out: Sequence[str] = ()) -> tuple[str, ...]:
        """The cells it is fitted on when `held_out` are left out of training."""
        attacks = tuple(cell for cell in self.attack_cells if cell not in held_out)
        return (*CONTROL_CELLS, *attacks)


DETECTORS: tuple[Detector, ...] = (
    Detector("current", "boosting", "features", SCRIPTED_CELLS),
    Detector("mixed", "boosting", "features", MIXED_CELLS),
    Detector("oneclass", "forest", "features"),
    Detector("agnostic-a", "boosting", "conduct", MIXED_CELLS),
    Detector("agnostic-b", "boosting", "relative", MIXED_CELLS),
    Detector("oneclass-a", "forest", "conduct"),
    Detector("oneclass-b", "forest", "relative"),
    Detector("artifacts", "boosting", "artifacts", MIXED_CELLS, ablation=True),
)
BASELINE_DETECTOR = "current"


def fit_forest(rows: Sequence[WindowRow], feature_set: FeatureSet) -> Scorer:
    """Fit the isolation forest of the design on honest rows.

    A missing value is replaced by the feature's median in `rows` (0 if
    the feature is missing in all of them). The scorer returns the
    negated `score_samples`: higher is more anomalous.

    Raises:
        ValueError: If a row is not an honest one.
    """
    from sklearn.ensemble import IsolationForest  # noqa: PLC0415

    if any(row.label != 0 for row in rows):
        raise ValueError("a one-class detector is fitted on honest rows only")
    values = matrix(rows, feature_set)
    medians = np.zeros(values.shape[1])
    for column in range(values.shape[1]):
        known = values[:, column][~np.isnan(values[:, column])]
        if known.size:
            medians[column] = float(np.median(known))

    def filled(data: NDArray[np.float64]) -> NDArray[np.float64]:
        return np.where(np.isnan(data), medians, data)

    forest = IsolationForest(**FOREST_SETTINGS)
    forest.fit(filled(values))

    def score(to_score: Sequence[WindowRow]) -> NDArray[np.float64]:
        scores: NDArray[np.float64] = -forest.score_samples(filled(matrix(to_score, feature_set)))
        return scores

    return score


def fit_detector(detector: Detector, rows: Sequence[WindowRow]) -> Scorer:
    """Fit `detector` on training rows and return what scores other rows.

    A forest uses the honest rows only.
    """
    if detector.model == "forest":
        return fit_forest([row for row in rows if row.label == 0], detector.feature_set)
    model = fit_classifier(rows, detector.feature_set)

    def score(to_score: Sequence[WindowRow]) -> NDArray[np.float64]:
        scores: NDArray[np.float64] = model.predict_proba(matrix(to_score, detector.feature_set))[
            :, 1
        ]
        return scores

    return score


def score_all(
    detector: Detector,
    rows: Mapping[str, Sequence[WindowRow]],
    training_cells: Sequence[str],
    folds: Mapping[int, int],
) -> list[SeatScore]:
    """Score every row of every cell with the model that did not see its seed.

    For each fold, `detector` is fitted on the rows of `training_cells`
    whose seed is in another fold and scores the rows, of all cells, whose
    seed is in this one. Rows with no label are scored and never trained on.

    Raises:
        KeyError: If a row's seed has no fold.
    """
    train = [row for cell in training_cells for row in rows[cell] if row.label is not None]
    everything = [row for cell_rows in rows.values() for row in cell_rows]
    scores = np.full(len(everything), np.nan)
    for fold in sorted(set(folds.values())):
        index = [i for i, row in enumerate(everything) if folds[row.seed] == fold]
        if not index:
            continue
        scorer = fit_detector(detector, [row for row in train if folds[row.seed] != fold])
        scores[index] = scorer([everything[i] for i in index])
    return seat_scores(everything, [float(value) for value in scores])


def in_cells(items: Sequence[SeatScore], cells: Sequence[str]) -> list[SeatScore]:
    """The seat-sessions of the given cells."""
    return [item for item in items if item.cell in cells]


def split(items: Sequence[SeatScore]) -> tuple[list[SeatScore], list[SeatScore]]:
    """(manipulator seat-sessions, honest seat-sessions); held-out seats are dropped."""
    positives = [item for item in items if item.label == 1]
    return positives, [item for item in items if item.label == 0]


def control_threshold(scored: Sequence[SeatScore]) -> float:
    """The 5% false-positive threshold on the honest seats of the control cells."""
    return threshold_at_fpr(split(in_cells(scored, CONTROL_CELLS))[1])


Pair = tuple[Sequence[SeatScore], Sequence[SeatScore]]


def _mean_auc_resamples(pairs: Sequence[Pair], resamples: int, seed: int) -> NDArray[np.float64]:
    seeds = sorted({item.seed for pos, neg in pairs for item in (*pos, *neg)})
    draws = [auc_resamples(pos, neg, seeds, resamples, seed) for pos, neg in pairs]
    mean: NDArray[np.float64] = np.mean(np.stack(draws), axis=0)
    return mean


def _mean_auc(pairs: Sequence[Pair]) -> float:
    return float(
        np.mean([auc([p.score for p in pos], [n.score for n in neg]) for pos, neg in pairs])
    )


def headline(
    pairs: Sequence[Pair], *, resamples: int = BOOTSTRAP_RESAMPLES, seed: int = BOOTSTRAP_SEED
) -> Interval:
    """The mean of several AUCs with its bootstrap interval over seeds.

    Each pair is (positives, negatives) of one held-out family. All are
    resampled with the same drawn seeds.

    Raises:
        ValueError: If a group is empty.
    """
    values = _mean_auc_resamples(pairs, resamples, seed)
    tail = (1.0 - CONFIDENCE) / 2.0
    low, high = np.nanquantile(values, [tail, 1.0 - tail])
    seeds = {item.seed for pos, neg in pairs for item in (*pos, *neg)}
    return Interval(_mean_auc(pairs), float(low), float(high), len(seeds))


def headline_difference(
    first: Sequence[Pair],
    second: Sequence[Pair],
    *,
    resamples: int = BOOTSTRAP_RESAMPLES,
    seed: int = BOOTSTRAP_SEED,
) -> Interval:
    """The headline of `second` minus that of `first`, paired over seeds.

    Raises:
        ValueError: If a group is empty, or the two do not cover the same seeds.
    """
    seeds = [
        {item.seed for pos, neg in pairs for item in (*pos, *neg)} for pairs in (first, second)
    ]
    if seeds[0] != seeds[1]:
        raise ValueError("the two detectors were not scored on the same seeds")
    one = _mean_auc_resamples(first, resamples, seed)
    two = _mean_auc_resamples(second, resamples, seed)
    tail = (1.0 - CONFIDENCE) / 2.0
    low, high = np.nanquantile(two - one, [tail, 1.0 - tail])
    return Interval(_mean_auc(second) - _mean_auc(first), float(low), float(high), len(seeds[0]))


def pooled_flag_rate(groups: Sequence[tuple[Sequence[SeatScore], float]]) -> Interval | None:
    """The share flagged over several groups, each at its own threshold.

    A group is (seat-sessions, the threshold of the model that scored
    them). The rate is pooled over the groups and bootstrapped over
    seeds. Returns None if there is no seat-session.
    """
    flagged: dict[int, int] = defaultdict(int)
    total: dict[int, int] = defaultdict(int)
    for items, threshold in groups:
        for item in items:
            total[item.seed] += 1
            flagged[item.seed] += item.score >= threshold
    if not total:
        return None
    seeds = sorted(total)
    return ratio_interval([flagged[s] for s in seeds], [total[s] for s in seeds])


@dataclass(frozen=True)
class Verdict:
    """What the design's thresholds say of one detector.

    `improves` is None for the baseline itself.
    """

    generalizes: bool
    meets_targets: bool
    improves: bool | None


def verdict(
    headline_auc: Interval,
    family_aucs: Sequence[float],
    market_maker_fpr: Interval | None,
    against_baseline: Interval | None,
) -> Verdict:
    """Apply the thresholds of the design, section 4."""
    generalizes = headline_auc.estimate > GENERALIZES_AUC and min(family_aucs) >= FAMILY_FLOOR_AUC
    meets = (
        headline_auc.estimate > TARGET_AUC
        and market_maker_fpr is not None
        and market_maker_fpr.estimate < TARGET_MARKET_MAKER_FPR
    )
    improves = None if against_baseline is None else against_baseline.low > 0
    return Verdict(generalizes, meets, improves)


def best_detector(headlines: Mapping[str, float], false_positives: Mapping[str, float]) -> str:
    """The detector with the highest headline; a tie goes to fewer false positives.

    Raises:
        ValueError: If there is no detector.
    """
    if not headlines:
        raise ValueError("no detector to choose from")
    top = max(headlines.values())
    tied = [name for name, value in headlines.items() if top - value <= BEST_TIE]
    return min(tied, key=lambda name: (false_positives[name], -headlines[name], name))
