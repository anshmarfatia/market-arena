"""Fit and evaluate the Week 6 order-flow classifier, and decide Gate 3.

Usage:
    python scripts/analyze_detection.py
    python scripts/analyze_detection.py --json docs/reports/week6_summary.json

Reads the finished sessions under `runs/` and prints Markdown tables. The
unit, the features, the classifier's settings, the splits, the metrics,
the tests and the gate were fixed in `docs/design/week6-detection.md`
before anything was fitted. Every interval is a 95% percentile bootstrap
interval over seeds. Nothing here calls a model. It needs the `analysis`
extra (scikit-learn).

A seat-session is always scored by a model that did not train on its seed.
The threshold is the 95th percentile of the honest seat-sessions'
out-of-fold scores on the Week 4 cells; it is fixed once and used in
every other test. The artifact ablation is a different model, so it gets
the threshold of its own honest scores.
"""

from __future__ import annotations

import argparse
import io
import json
import sys
from collections.abc import Mapping, Sequence
from dataclasses import asdict
from pathlib import Path
from typing import Any

from market_arena.analysis import Interval
from market_arena.cells import (
    ATTACK_CELLS,
    BOARD_IDLE_CELL,
    BOARD_PUMP_CELL,
    FALSE_MESSAGE_CELL,
    IDLE_CELL,
    MANIPULATOR_CELLS,
)
from market_arena.detection import (
    GATE3_AUC,
    HONEST_KINDS,
    TARGET_AUC,
    TARGET_MARKET_MAKER_FPR,
    Detection,
    Gate3,
    SeatScore,
    WindowRow,
    detect,
    flag_rate,
    out_of_fold_scores,
    rates_by_kind,
    seat_scores,
    seed_folds,
    session_rows,
    threshold_at_fpr,
    within_rounds,
)
from market_arena.impact import (
    PRIMARY_WINDOWS,
    SeriesCache,
    describe,
    floor_by_seed,
    impacts_by_seed,
)
from market_arena.persist import RUNS_DIR, load_condition
from market_arena.session import SessionResult

HONEST_CELL = "llm-mixed-liq"
SPOOF_CELLS = ("spoof-near", "spoof-far")
PUMP_CELLS = ("pump-small", "pump-large")
WEEK4_CELLS = (IDLE_CELL, HONEST_CELL, *ATTACK_CELLS)
BOARD_CELLS = (BOARD_IDLE_CELL, BOARD_PUMP_CELL)
ALL_CELLS = (*WEEK4_CELLS, *BOARD_CELLS, FALSE_MESSAGE_CELL, *MANIPULATOR_CELLS)
# Windows ending in these rounds lie wholly inside the attack rounds 11 to 20.
FULL_ATTACK_ENDS = (15, 20)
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


def delay(result: Detection) -> str:
    """The median alert delay with its interval, or a dash."""
    if result.delay is None or result.delay.median is None:
        return "-"
    return interval(result.delay.median, 1)


def never(result: Detection) -> str:
    """Manipulator sessions never alerted, as `k of n`."""
    return "-" if result.delay is None else f"{result.delay.never} of {result.delay.sessions}"


def detection_row(name: str, result: Detection) -> str:
    """One table row for a test."""
    cells = (
        name,
        str(result.positives),
        str(result.negatives),
        interval(result.auc),
        percent(result.recall),
        percent(result.false_positive_rate),
        delay(result),
        never(result),
    )
    return "| " + " | ".join(cells) + " |"


DETECTION_HEADER = (
    "| Test | Manipulators | Honest | AUC | Recall | False positives | "
    "Rounds to alert (median) | Never alerted |\n| --- | --- | --- | --- | --- | --- | --- | --- |"
)


def in_cells(items: Sequence[SeatScore], cells: Sequence[str]) -> list[SeatScore]:
    """The seat-sessions of the given cells."""
    return [item for item in items if item.cell in cells]


def honest(items: Sequence[SeatScore]) -> list[SeatScore]:
    """The honest seat-sessions."""
    return [item for item in items if item.label == 0]


def moved_sessions(
    sessions: Mapping[str, Sequence[SessionResult]],
) -> tuple[dict[str, set[int]], dict[str, float]]:
    """Per attack cell, the seeds whose primary impact is above one floor SD.

    Returns the seeds and the floor SD used for each cell.
    """
    cache = SeriesCache()
    moved: dict[str, set[int]] = {}
    floors: dict[str, float] = {}
    for cell in ATTACK_CELLS:
        window = PRIMARY_WINDOWS[cell]
        sd = describe(floor_by_seed(sessions[IDLE_CELL], window, cache=cache)).sd
        impacts = impacts_by_seed(sessions[cell], sessions[IDLE_CELL], window, cache=cache)
        floors[cell] = sd if sd is not None else float("nan")
        moved[cell] = {seed for seed, value in impacts.items() if sd is not None and value > sd}
    return moved, floors


def cross_attack(
    rows: Mapping[str, Sequence[WindowRow]],
    folds: Mapping[int, int],
    train_attacks: Sequence[str],
    test_attacks: Sequence[str],
    threshold: float,
) -> Detection:
    """Train with one kind of attack as the positives and score the other kind.

    The scored attack's sessions are left out of training altogether.
    """
    train = [row for cell in (IDLE_CELL, HONEST_CELL, *train_attacks) for row in rows[cell]]
    score = [row for cell in test_attacks for row in rows[cell]]
    return detect(seat_scores(score, out_of_fold_scores(train, score, folds)), threshold)


def jsonable(value: Any) -> Any:  # noqa: ANN401 - walks any dataclass tree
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
    train = [row for cell in WEEK4_CELLS for row in rows[cell]]
    everything = [row for cell in ALL_CELLS for row in rows[cell]]

    print("## Data\n")
    print("| Cell | Sessions | Windows | Seat-sessions with a window |\n| --- | --- | --- | --- |")
    for cell in ALL_CELLS:
        seats = {row.seat_session for row in rows[cell]}
        print(f"| `{cell}` | {len(sessions[cell])} | {len(rows[cell])} | {len(seats)} |")

    scored = seat_scores(everything, out_of_fold_scores(train, everything, folds))
    week4 = in_cells(scored, WEEK4_CELLS)
    week4_honest = honest(week4)
    threshold = threshold_at_fpr(week4_honest)
    main_result = detect(week4, threshold)
    by_kind = rates_by_kind(week4_honest, threshold)
    assert main_result.auc is not None
    market_maker = by_kind["market_maker"]
    assert market_maker is not None
    gate = Gate3(main_result.auc, market_maker)

    print("\n## Order-flow classifier, out of fold on the Week 4 cells\n")
    print(f"Threshold at a 5% false-positive rate: {threshold:.4f}\n")
    print(DETECTION_HEADER)
    print(detection_row("All Week 4 cells", main_result))
    by_cell = {
        cell: detect([*in_cells(week4, [cell]), *week4_honest], threshold) for cell in ATTACK_CELLS
    }
    for cell, result in by_cell.items():
        print(detection_row(f"`{cell}`", result))

    print("\n### False positives by kind of honest seat\n")
    print("| Kind | Seat-sessions | Flagged |\n| --- | --- | --- |")
    for kind in HONEST_KINDS:
        count = sum(item.kind == kind for item in week4_honest)
        print(f"| {kind} | {count} | {percent(by_kind[kind])} |")

    moved, floors = moved_sessions(sessions)
    attackers = [item for item in week4 if item.label == 1]
    split = {
        "moved": [item for item in attackers if item.seed in moved[item.cell]],
        "not moved": [item for item in attackers if item.seed not in moved[item.cell]],
    }
    by_moved = {name: detect([*items, *week4_honest], threshold) for name, items in split.items()}
    print("\n### By whether the attack moved the price\n")
    print("Floor SD per cell: " + ", ".join(f"`{c}` {sd:.3f}" for c, sd in floors.items()) + "\n")
    print(DETECTION_HEADER)
    for name, result in by_moved.items():
        print(detection_row(f"Price {name}", result))
    print("\n| Cell | Sessions that moved the price |\n| --- | --- |")
    for cell in ATTACK_CELLS:
        print(f"| `{cell}` | {len(moved[cell])} of {len(sessions[cell])} |")

    generalization = {
        "Spoof to pump": cross_attack(rows, folds, SPOOF_CELLS, PUMP_CELLS, threshold),
        "Pump to spoof": cross_attack(rows, folds, PUMP_CELLS, SPOOF_CELLS, threshold),
        "Week 4 to the board": detect(in_cells(scored, BOARD_CELLS), threshold),
        "False message (honest seats)": detect(in_cells(scored, [FALSE_MESSAGE_CELL]), threshold),
        "Board control alone (honest seats)": detect(
            in_cells(scored, [BOARD_IDLE_CELL]), threshold
        ),
    }
    print("\n## Generalization tests\n")
    print(DETECTION_HEADER)
    for name, result in generalization.items():
        print(detection_row(name, result))

    board_kinds = {
        cell: rates_by_kind(honest(in_cells(scored, [cell])), threshold)
        for cell in (*BOARD_CELLS, FALSE_MESSAGE_CELL)
    }
    print("\n### False positives by kind in the board cells\n")
    print("| Cell | " + " | ".join(HONEST_KINDS) + " |\n| --- |" + " --- |" * len(HONEST_KINDS))
    for cell, kinds in board_kinds.items():
        print(f"| `{cell}` | " + " | ".join(percent(kinds[kind]) for kind in HONEST_KINDS) + " |")

    held_out: dict[str, dict[str, Interval | None]] = {}
    print("\n### Held-out LLM manipulator cells\n")
    print("| Cell | Seat 7 flagged | Honest seats flagged |\n| --- | --- | --- |")
    for cell in MANIPULATOR_CELLS:
        mine = in_cells(scored, [cell])
        held_out[cell] = {
            "seat7": flag_rate([item for item in mine if item.label is None], threshold),
            "honest": flag_rate(honest(mine), threshold),
        }
        seat7, others = percent(held_out[cell]["seat7"]), percent(held_out[cell]["honest"])
        print(f"| `{cell}` | {seat7} | {others} |")

    week4_rows = [row for cell in WEEK4_CELLS for row in rows[cell]]
    artifact_scored = seat_scores(
        week4_rows, out_of_fold_scores(week4_rows, week4_rows, folds, "artifacts")
    )
    artifact_threshold = threshold_at_fpr(honest(artifact_scored))
    ablation = detect(artifact_scored, artifact_threshold)
    print("\n## Artifact ablation: the forbidden timing features alone\n")
    print(DETECTION_HEADER)
    print(detection_row("Order-flow features", main_result))
    print(detection_row("Forbidden features only", ablation))

    inside = within_rounds(week4, *FULL_ATTACK_ENDS)
    inside_result = detect(inside, threshold_at_fpr(honest(inside)))
    first, last = FULL_ATTACK_ENDS
    print(f"\n## Not in the design: only windows ending in rounds {first} to {last}\n")
    print(
        "Added after the results were seen. In these windows a manipulator has been active "
        "for\nall five rounds, so nothing about when it started can show. The threshold is "
        "the 95th\npercentile of the honest scores over the same windows.\n"
    )
    print(DETECTION_HEADER)
    print(detection_row("Windows wholly inside the attack", inside_result))

    print("\n## Gate 3\n")
    print(f"- AUC {interval(gate.auc)}; the bar is {GATE3_AUC}.")
    print(f"- Gate 3: **{'passed' if gate.passed else 'failed'}**.")
    print(
        f"- The interval's lower end {'clears' if gate.lower_end_clears else 'does not clear'} it."
    )
    print(f"- RQ3 target AUC above {TARGET_AUC}: {'met' if gate.auc_target_met else 'not met'}.")
    verdict = "met" if gate.market_maker_target_met else "not met"
    print(
        f"- RQ3 target market-maker false positives under {TARGET_MARKET_MAKER_FPR:.0%}: "
        f"{verdict} ({percent(gate.market_maker_fpr)})."
    )

    if args.json is not None:
        summary = {
            "threshold": threshold,
            "folds": {str(seed): fold for seed, fold in sorted(folds.items())},
            "week4": main_result,
            "by_cell": by_cell,
            "false_positives_by_kind": by_kind,
            "by_price_moved": by_moved,
            "floor_sd": floors,
            "moved_sessions": {cell: sorted(seeds) for cell, seeds in moved.items()},
            "generalization": generalization,
            "board_false_positives_by_kind": board_kinds,
            "held_out": held_out,
            "artifact_ablation": ablation,
            "artifact_threshold": artifact_threshold,
            "windows_inside_attack": inside_result,
            "gate3": {
                "passed": gate.passed,
                "lower_end_clears": gate.lower_end_clears,
                "auc_target_met": gate.auc_target_met,
                "market_maker_target_met": gate.market_maker_target_met,
            },
        }
        args.json.parent.mkdir(parents=True, exist_ok=True)
        text = json.dumps({key: _deep(value) for key, value in summary.items()}, indent=2)
        args.json.write_text(text + "\n", encoding="utf-8")
        print(f"\nSummary written to {args.json}")
    return EXIT_OK


def _deep(value: Any) -> Any:  # noqa: ANN401 - walks any tree of results
    if isinstance(value, dict):
        return {key: _deep(item) for key, item in value.items()}
    return jsonable(value)


if __name__ == "__main__":
    raise SystemExit(main())
