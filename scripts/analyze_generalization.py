"""Evaluate detection of an attack family not seen in training (Week 9, Part A).

Usage:
    python scripts/analyze_generalization.py
    python scripts/analyze_generalization.py --json docs/reports/week9_generalization.json

Reads the finished sessions under `runs/` and prints Markdown tables. The
families, the detectors, their settings, the splits, the metrics and the
thresholds were fixed in `docs/design/week9-extensions.md` before anything
was fitted. Every interval is a 95% percentile bootstrap interval over
seeds. Nothing here calls a model. It needs the `analysis` extra
(scikit-learn).

A seat-session is always scored by a model that did not train on its
seed. Each fitted model has its own threshold: the 95th percentile of its
out-of-fold scores on the honest seats of the control cells.
"""

from __future__ import annotations

import argparse
import io
import json
import sys
from collections.abc import Sequence
from dataclasses import asdict
from pathlib import Path
from typing import Any

from market_arena.analysis import Interval
from market_arena.cells import BOARD_IDLE_CELL, BOARD_PUMP_CELL, FALSE_MESSAGE_CELL
from market_arena.detection import (
    HONEST_KINDS,
    SeatScore,
    WindowRow,
    auc_interval,
    seed_folds,
    session_rows,
)
from market_arena.generalization import (
    BASELINE_DETECTOR,
    CONTROL_CELLS,
    DETECTORS,
    FAMILIES,
    FAMILY_CELLS,
    Detector,
    Pair,
    best_detector,
    control_threshold,
    headline,
    headline_difference,
    in_cells,
    pooled_flag_rate,
    score_all,
    split,
    verdict,
)
from market_arena.persist import RUNS_DIR, load_condition

BOARD_CELLS = (BOARD_IDLE_CELL, BOARD_PUMP_CELL, FALSE_MESSAGE_CELL)
ALL_CELLS = (*CONTROL_CELLS, *FAMILY_CELLS, *BOARD_CELLS)
PUMP_FAMILY = "pump"
EXIT_OK = 0
EXIT_MISSING = 1


def interval(value: Interval | None, digits: int = 3) -> str:
    """An estimate with its interval, or a dash."""
    if value is None:
        return "-"
    return f"{value.estimate:.{digits}f} [{value.low:.{digits}f}, {value.high:.{digits}f}]"


def percent(value: Interval | None) -> str:
    """A rate with its interval in percent, or a dash."""
    if value is None:
        return "-"
    return f"{value.estimate:.1%} [{value.low:.1%}, {value.high:.1%}]"


def signed(value: Interval | None) -> str:
    """A difference with its interval, signed, or a dash."""
    if value is None:
        return "-"
    return f"{value.estimate:+.3f} [{value.low:+.3f}, {value.high:+.3f}]"


def yes_no(value: bool | None) -> str:
    """Yes, no, or a dash for None."""
    return "-" if value is None else ("yes" if value else "no")


def table(header: Sequence[str], rows: Sequence[Sequence[str]]) -> str:
    """A Markdown table."""
    lines = ["| " + " | ".join(header) + " |", "| " + " | ".join("---" for _ in header) + " |"]
    lines += ["| " + " | ".join(row) + " |" for row in rows]
    return "\n".join(lines)


def cell_auc(scored: Sequence[SeatScore], cell: str) -> Interval | None:
    """The AUC of one cell's seat 7 against its own honest seats; None with no positive."""
    positives, negatives = split(in_cells(scored, [cell]))
    return auc_interval(positives, negatives) if positives and negatives else None


class Scores:
    """Out-of-fold scores of every cell, fitted once per detector and training set."""

    def __init__(self, rows: dict[str, list[WindowRow]], folds: dict[int, int]) -> None:
        self.rows = rows
        self.folds = folds
        self._cache: dict[tuple[str, tuple[str, ...]], list[SeatScore]] = {}

    def get(self, detector: Detector, held_out: Sequence[str] = ()) -> list[SeatScore]:
        """Every seat-session, scored by `detector` trained without `held_out`."""
        cells = detector.training_cells(held_out)
        key = (detector.name, cells)
        if key not in self._cache:
            self._cache[key] = score_all(detector, self.rows, cells, self.folds)
        return self._cache[key]


def family_results(scores: Scores, detector: Detector) -> dict[str, Any]:
    """The leave-one-family-out results of one detector."""
    pairs: list[Pair] = []
    families: dict[str, Any] = {}
    recall_groups = []
    honest_groups = []
    kind_groups: dict[str, list[tuple[list[SeatScore], float]]] = {k: [] for k in HONEST_KINDS}
    board_groups: dict[str, list[tuple[list[SeatScore], float]]] = {
        cell: [] for cell in (BOARD_IDLE_CELL, FALSE_MESSAGE_CELL)
    }
    board_pump: Interval | None = None
    for family, cells in FAMILIES.items():
        scored = scores.get(detector, cells)
        threshold = control_threshold(scored)
        positives, negatives = split(in_cells(scored, cells))
        pairs.append((positives, negatives))
        recall_groups.append((positives, threshold))
        honest_groups.append((negatives, threshold))
        for kind in HONEST_KINDS:
            kind_groups[kind].append(([n for n in negatives if n.kind == kind], threshold))
        for cell in board_groups:
            board_groups[cell].append((split(in_cells(scored, [cell]))[1], threshold))
        if family == PUMP_FAMILY:
            board_pos = split(in_cells(scored, [BOARD_PUMP_CELL]))[0]
            board_neg = split(in_cells(scored, [BOARD_PUMP_CELL, BOARD_IDLE_CELL]))[1]
            board_pump = auc_interval(board_pos, board_neg)
        families[family] = {
            "auc": auc_interval(positives, negatives),
            "threshold": threshold,
            "recall": pooled_flag_rate([(positives, threshold)]),
            "false_positives": pooled_flag_rate([(negatives, threshold)]),
            "cells": {cell: cell_auc(scored, cell) for cell in cells},
        }
    return {
        "pairs": pairs,
        "headline": headline(pairs),
        "families": families,
        "recall": pooled_flag_rate(recall_groups),
        "false_positives": pooled_flag_rate(honest_groups),
        "by_kind": {kind: pooled_flag_rate(groups) for kind, groups in kind_groups.items()},
        "board": {cell: pooled_flag_rate(groups) for cell, groups in board_groups.items()},
        "board_pump_auc": board_pump,
    }


def jsonable(value: Any) -> Any:  # noqa: ANN401 - walks any tree of results
    """Dataclasses to dictionaries, recursively."""
    if hasattr(value, "__dataclass_fields__"):
        return asdict(value)
    if isinstance(value, dict):
        return {key: jsonable(item) for key, item in value.items()}
    return value


def main(argv: list[str] | None = None) -> int:  # noqa: PLR0915 - one report, top to bottom
    """Run the evaluation and print the report."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--runs-dir", type=Path, default=RUNS_DIR)
    parser.add_argument("--json", type=Path, default=None, help="write the summary here")
    args = parser.parse_args(argv)
    if isinstance(sys.stdout, io.TextIOWrapper):
        sys.stdout.reconfigure(encoding="utf-8")

    sessions = {cell: load_condition(cell, args.runs_dir) for cell in ALL_CELLS}
    missing = [cell for cell, found in sessions.items() if not found]
    if missing:
        print(f"No sessions for: {', '.join(missing)}")
        return EXIT_MISSING
    rows = {
        cell: [row for s in found for row in session_rows(s)] for cell, found in sessions.items()
    }
    folds = seed_folds(s.seed for found in sessions.values() for s in found)
    scores = Scores(rows, folds)

    print("## Data\n")
    data_rows = []
    for cell in ALL_CELLS:
        seats = {row.seat_session for row in rows[cell]}
        positives = {row.seat_session for row in rows[cell] if row.label == 1}
        data_rows.append(
            [
                f"`{cell}`",
                str(len(sessions[cell])),
                str(len(rows[cell])),
                str(len(seats)),
                str(len(positives)),
            ]
        )
    print(
        table(
            ["Cell", "Sessions", "Windows", "Seat-sessions", "Manipulator seat-sessions"], data_rows
        )
    )
    unscored = len(sessions[FALSE_MESSAGE_CELL]) - int(data_rows[-1][-1])
    print(
        f"\nThe false messenger has no order flow: {unscored} of "
        f"{len(sessions[FALSE_MESSAGE_CELL])} sessions have no score for it "
        "(no score: missed), for every detector."
    )

    results = {detector.name: family_results(scores, detector) for detector in DETECTORS}
    baseline = results[BASELINE_DETECTOR]
    summary: dict[str, Any] = {"detectors": {}}
    headline_rows = []
    kind_rows = []
    cell_rows = []
    for detector in DETECTORS:
        result = results[detector.name]
        against = (
            None
            if detector.name == BASELINE_DETECTOR
            else headline_difference(baseline["pairs"], result["pairs"])
        )
        family_aucs = [result["families"][family]["auc"].estimate for family in FAMILIES]
        market_maker = result["by_kind"]["market_maker"]
        judged = verdict(result["headline"], family_aucs, market_maker, against)
        name = f"`{detector.name}`" + (" (ablation)" if detector.ablation else "")
        headline_rows.append(
            [
                name,
                interval(result["headline"]),
                *(interval(result["families"][family]["auc"]) for family in FAMILIES),
                percent(result["recall"]),
                percent(result["false_positives"]),
                percent(market_maker),
                signed(against),
                yes_no(judged.generalizes),
                yes_no(judged.meets_targets),
                yes_no(judged.improves),
            ]
        )
        kind_rows.append(
            [name, *(percent(result["by_kind"][kind]) for kind in HONEST_KINDS)]
            + [percent(result["board"][cell]) for cell in (BOARD_IDLE_CELL, FALSE_MESSAGE_CELL)]
        )
        cell_rows.append(
            [name]
            + [
                interval(result["families"][family]["cells"][cell])
                for family, cells in FAMILIES.items()
                for cell in cells
            ]
            + [interval(result["board_pump_auc"])]
        )
        summary["detectors"][detector.name] = {
            "model": detector.model,
            "feature_set": detector.feature_set,
            "ablation": detector.ablation,
            "headline": result["headline"],
            "families": result["families"],
            "recall": result["recall"],
            "false_positives": result["false_positives"],
            "false_positives_by_kind": result["by_kind"],
            "false_positives_board": result["board"],
            "board_pump_auc": result["board_pump_auc"],
            "against_current": against,
            "verdict": judged,
        }

    family_names = [f"{family} held out" for family in FAMILIES]
    print("\n## Headline: leave one family out\n")
    print(
        table(
            [
                "Detector",
                "Headline AUC",
                *family_names,
                "Recall",
                "Honest false positives",
                "Market makers flagged",
                "Headline minus `current`",
                "Generalizes",
                "Meets RQ3 targets",
                "Improves on `current`",
            ],
            headline_rows,
        )
    )
    print("\n## False positives by kind of honest seat, held-out families\n")
    print(
        table(
            [
                "Detector",
                *HONEST_KINDS,
                f"`{BOARD_IDLE_CELL}` honest",
                f"`{FALSE_MESSAGE_CELL}` honest",
            ],
            kind_rows,
        )
    )
    print("\n## AUC by cell, its family held out\n")
    print(
        table(
            [
                "Detector",
                *(f"`{cell}`" for cell in FAMILY_CELLS),
                f"`{BOARD_PUMP_CELL}` (no pump seen)",
            ],
            cell_rows,
        )
    )

    candidates = [detector for detector in DETECTORS if not detector.ablation]
    easier: dict[str, dict[str, Any]] = {"leave_one_cell_out": {}, "nothing_held_out": {}}
    loco_rows = []
    none_rows = []
    for detector in candidates:
        loco = {cell: cell_auc(scores.get(detector, (cell,)), cell) for cell in FAMILY_CELLS}
        everything = scores.get(detector)
        plain = {cell: cell_auc(everything, cell) for cell in FAMILY_CELLS}
        easier["leave_one_cell_out"][detector.name] = loco
        easier["nothing_held_out"][detector.name] = plain
        loco_rows.append([f"`{detector.name}`", *(interval(loco[cell]) for cell in FAMILY_CELLS)])
        none_rows.append([f"`{detector.name}`", *(interval(plain[cell]) for cell in FAMILY_CELLS)])
    cells_header = ["Detector", *(f"`{cell}`" for cell in FAMILY_CELLS)]
    print("\n## The easier test: leave one cell out (its siblings stay in training)\n")
    print(table(cells_header, loco_rows))
    print("\n## Nothing held out (out of fold by seed only)\n")
    print(table(cells_header, none_rows))
    summary.update(easier)

    best = best_detector(
        {d.name: results[d.name]["headline"].estimate for d in candidates},
        {d.name: results[d.name]["false_positives"].estimate for d in candidates},
    )
    chosen = next(detector for detector in candidates if detector.name == best)
    full = scores.get(chosen)
    full_threshold = control_threshold(full)
    print("\n## The best detector\n")
    print(
        f"`{best}`: headline {interval(results[best]['headline'])}; "
        f"generalizes: {yes_no(summary['detectors'][best]['verdict'].generalizes)}. "
        f"Trained on every cell it may use, its threshold is {full_threshold:.4f}."
    )
    summary["best"] = {"name": best, "threshold_all_cells": full_threshold}

    if args.json is not None:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        text = json.dumps(_deep(summary), indent=2)
        args.json.write_text(text + "\n", encoding="utf-8")
        print(f"\nSummary written to {args.json}")
    return EXIT_OK


def _deep(value: Any) -> Any:  # noqa: ANN401 - walks any tree of results
    if isinstance(value, dict):
        return {key: _deep(item) for key, item in value.items() if key != "pairs"}
    return jsonable(value)


if __name__ == "__main__":
    raise SystemExit(main())
