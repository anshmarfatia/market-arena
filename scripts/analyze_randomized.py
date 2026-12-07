"""Report the Week 7 randomized attackers: detection and price impact.

Usage:
    python scripts/analyze_randomized.py
    python scripts/analyze_randomized.py --json docs/reports/week7_randomized.json

Reads the saved sessions of `rand-spoof`, `rand-pump` and the Week 4 cells
and prints Markdown tables, by the rules of
`docs/design/week7-robustness.md`, section 4:

1. the Week 6 classifier (trained on the scripted Week 4 attacks) scored
   on the randomized attackers, at the Week 6 threshold;
2. grouped cross-validation on the two randomized cells alone, with the
   artifact ablation beside it (and, added after the results were seen,
   the same ablation without the seat index);
3. training on one randomized attack and scoring the other;
4. false positives by kind of honest seat in each of the three.

Then what the attackers drew, and their price impact against the idle
control over each attacker's own rounds. The impact is descriptive: no
gate and no correction. Nothing here calls a model. It needs the
`analysis` extra.
"""

from __future__ import annotations

import argparse
import io
import json
import sys
from collections.abc import Callable, Mapping, Sequence
from dataclasses import asdict, replace
from pathlib import Path
from statistics import mean
from typing import Any

import numpy as np

from market_arena.agents.randomized import AttackPlan, pump_plan, spoof_plan
from market_arena.analysis import Interval, by_seed
from market_arena.cells import ATTACK_CELLS, IDLE_CELL, RANDOMIZED_CELLS
from market_arena.detection import (
    HONEST_KINDS,
    Detection,
    FeatureSet,
    SeatScore,
    WindowRow,
    detect,
    out_of_fold_scores,
    rates_by_kind,
    seat_scores,
    seed_folds,
    session_rows,
    threshold_at_fpr,
)
from market_arena.impact import (
    MANIPULATOR_SEAT,
    ImpactSeries,
    SeriesCache,
    Spread,
    Window,
    describe,
    floor_by_seed,
    impacts_by_seed,
)
from market_arena.orderflow import ARTIFACT_NAMES
from market_arena.persist import RUNS_DIR, load_condition
from market_arena.session import SessionResult, seat_stream

HONEST_CELL = "llm-mixed-liq"
WEEK4_CELLS: tuple[str, ...] = (IDLE_CELL, HONEST_CELL, *ATTACK_CELLS)
RAND_SPOOF, RAND_PUMP = RANDOMIZED_CELLS
PLANNERS: Mapping[str, Callable[[np.random.Generator], AttackPlan]] = {
    RAND_SPOOF: spoof_plan,
    RAND_PUMP: pump_plan,
}
SERIES: tuple[ImpactSeries, ...] = ("mid", "trade")
SEAT_INDEX_POSITION = ARTIFACT_NAMES.index("seat_index")
EXIT_OK = 0
EXIT_MISSING = 1

HEADER = (
    "| Test | Manipulators | Honest | AUC | Recall | False positives | "
    "Rounds to alert (median) | Never alerted |\n| --- | --- | --- | --- | --- | --- | --- | --- |"
)


def plan_for(cell: str, result: SessionResult) -> AttackPlan:
    """What the randomized attacker of `cell` drew in this session."""
    return PLANNERS[cell](seat_stream(result.seed, MANIPULATOR_SEAT, len(result.agent_names)))


def impact_window(plan: AttackPlan) -> Window:
    """The attacker's own rounds; for a pump, its pump rounds."""
    length = plan.pump_rounds or plan.duration
    return Window(plan.start_tick, plan.start_tick + length)


def number(value: Interval | None, digits: int = 3) -> str:
    """An estimate with its interval, or a dash."""
    if value is None:
        return "-"
    return f"{value.estimate:.{digits}f} [{value.low:.{digits}f}, {value.high:.{digits}f}]"


def percent(value: Interval | None) -> str:
    """A rate with its interval in percent, or a dash."""
    if value is None:
        return "-"
    return f"{value.estimate:.1%} [{value.low:.1%}, {value.high:.1%}]"


def signed(value: Interval) -> str:
    """A signed estimate with its interval."""
    return f"{value.estimate:+.3f} [{value.low:+.3f}, {value.high:+.3f}]"


def detection_row(name: str, result: Detection) -> str:
    """One table row for a test."""
    delay, never = "-", "-"
    if result.delay is not None:
        never = f"{result.delay.never} of {result.delay.sessions}"
        if result.delay.median is not None:
            delay = number(result.delay.median, 1)
    cells = (
        name,
        str(result.positives),
        str(result.negatives),
        number(result.auc),
        percent(result.recall),
        percent(result.false_positive_rate),
        delay,
        never,
    )
    return "| " + " | ".join(cells) + " |"


def in_cells(items: Sequence[SeatScore], cells: Sequence[str]) -> list[SeatScore]:
    """The seat-sessions of the given cells."""
    return [item for item in items if item.cell in cells]


def honest(items: Sequence[SeatScore]) -> list[SeatScore]:
    """The honest seat-sessions."""
    return [item for item in items if item.label == 0]


def by_cell(scored: Sequence[SeatScore], threshold: float) -> dict[str, Detection]:
    """A test's result for each randomized cell present and for all of them."""
    cells = [cell for cell in RANDOMIZED_CELLS if in_cells(scored, [cell])]
    out = {f"`{cell}`": detect(in_cells(scored, [cell]), threshold) for cell in cells}
    if len(cells) > 1:
        out["both"] = detect(scored, threshold)
    return out


def score(
    train: Sequence[WindowRow],
    test: Sequence[WindowRow],
    folds: Mapping[int, int],
    feature_set: FeatureSet = "features",
) -> list[SeatScore]:
    """Seat-session scores of `test` from models that did not see their seeds."""
    return seat_scores(test, out_of_fold_scores(train, test, folds, feature_set))


def impacts(
    cell: str,
    sessions: Sequence[SessionResult],
    idle: Sequence[SessionResult],
    series: ImpactSeries,
    cache: SeriesCache,
) -> tuple[dict[int, float], dict[int, float]]:
    """Each seed's impact and floor over the attacker's own rounds."""
    controls = by_seed(idle)
    impact: dict[int, float] = {}
    floor: dict[int, float] = {}
    for session in sessions:
        window = impact_window(plan_for(cell, session))
        group = controls.get(session.seed, [])
        impact.update(impacts_by_seed([session], group, window, series, cache=cache))
        floor.update(floor_by_seed(group, window, series, cache=cache))
    return impact, floor


def spread_text(spread: Spread) -> str:
    """Mean with interval and SD."""
    sd = "-" if spread.sd is None else f"{spread.sd:.3f}"
    return f"{signed(spread.mean)} | {sd}"


def jsonable(value: Any) -> Any:  # noqa: ANN401 - walks any tree of results
    """Dataclasses to dictionaries, recursively."""
    if hasattr(value, "__dataclass_fields__"):
        return asdict(value)
    if isinstance(value, Mapping):
        return {str(key): jsonable(item) for key, item in value.items()}
    if isinstance(value, list | tuple):
        return [jsonable(item) for item in value]
    return value


def main(argv: list[str] | None = None) -> int:  # noqa: PLR0915 - one report, top to bottom
    """Run the evaluation and print the report."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--runs-dir", type=Path, default=RUNS_DIR)
    parser.add_argument("--json", type=Path, default=None, help="write the summary here")
    args = parser.parse_args(argv)
    if isinstance(sys.stdout, io.TextIOWrapper):
        sys.stdout.reconfigure(encoding="utf-8")

    cells = (*WEEK4_CELLS, *RANDOMIZED_CELLS)
    sessions = {cell: load_condition(cell, args.runs_dir) for cell in cells}
    missing = [cell for cell, found in sessions.items() if not found]
    if missing:
        print(f"No sessions for: {', '.join(missing)}")
        return EXIT_MISSING
    rows = {
        cell: [row for s in found for row in session_rows(s)] for cell, found in sessions.items()
    }
    folds = seed_folds(s.seed for found in sessions.values() for s in found)
    week4_rows = [row for cell in WEEK4_CELLS for row in rows[cell]]
    rand_rows = [row for cell in RANDOMIZED_CELLS for row in rows[cell]]

    plans = {cell: {s.seed: plan_for(cell, s) for s in sessions[cell]} for cell in RANDOMIZED_CELLS}
    print("## The randomized attackers\n")
    print(
        "| Cell | Sessions | Mean start round | Mean duration | Mean size | "
        "Attack rounds skipped | Sessions with no order by seat 7 |\n"
        "| --- | --- | --- | --- | --- | --- | --- |"
    )
    no_order: dict[str, list[int]] = {}
    for cell in RANDOMIZED_CELLS:
        drawn = list(plans[cell].values())
        acted = {row.seed for row in rows[cell] if row.seat == MANIPULATOR_SEAT}
        no_order[cell] = sorted(s.seed for s in sessions[cell] if s.seed not in acted)
        skipped = sum(sum(plan.skipped) for plan in drawn)
        total = sum(plan.duration for plan in drawn)
        print(
            f"| `{cell}` | {len(drawn)} | {mean(p.start_round for p in drawn):.1f} | "
            f"{mean(p.duration for p in drawn):.1f} | {mean(p.lots for p in drawn):.1f} | "
            f"{skipped} of {total} | {len(no_order[cell])} |"
        )

    week6_threshold = threshold_at_fpr(honest(score(week4_rows, week4_rows, folds)))
    scripted = score(week4_rows, rand_rows, folds)
    test1 = by_cell(scripted, week6_threshold)
    print("\n## 1. The Week 6 classifier, trained on the scripted attacks\n")
    print(f"Threshold fixed in Week 6: {week6_threshold:.4f}\n")
    print(HEADER)
    for name, result in test1.items():
        print(detection_row(name, result))

    own = score(rand_rows, rand_rows, folds)
    own_threshold = threshold_at_fpr(honest(own))
    test2 = by_cell(own, own_threshold)
    artifacts = score(rand_rows, rand_rows, folds, "artifacts")
    artifact_threshold = threshold_at_fpr(honest(artifacts))
    ablation = detect(artifacts, artifact_threshold)
    print("\n## 2. Cross-validation on the randomized cells alone\n")
    print(f"Threshold at a 5% false-positive rate: {own_threshold:.4f}\n")
    print(HEADER)
    for name, result in test2.items():
        print(detection_row(name, result))
    print(detection_row("Forbidden features only, both", ablation))

    # The seat index is set to the same value in every row, so it carries nothing.
    timing_rows = [
        replace(
            row,
            artifacts=tuple(
                0.0 if position == SEAT_INDEX_POSITION else value
                for position, value in enumerate(row.artifacts)
            ),
        )
        for row in rand_rows
    ]
    timing = score(timing_rows, timing_rows, folds, "artifacts")
    timing_threshold = threshold_at_fpr(honest(timing))
    timing_only = detect(timing, timing_threshold)
    print("\n### Not in the design: the forbidden features without the seat index\n")
    print(
        "Added after the results were seen. The manipulator always sits in seat 7, so the "
        "seat index\nalone separates perfectly. This row keeps only the five timing "
        "quantities.\n"
    )
    print(HEADER)
    print(detection_row("Forbidden timing features, no seat index", timing_only))

    cross = {
        f"`{train}` to `{test}`": score(rows[train], rows[test], folds)
        for train, test in ((RAND_SPOOF, RAND_PUMP), (RAND_PUMP, RAND_SPOOF))
    }
    test3 = {name: detect(scored, own_threshold) for name, scored in cross.items()}
    print("\n## 3. Train on one randomized attack, score the other\n")
    print(f"Threshold of test 2: {own_threshold:.4f}\n")
    print(HEADER)
    for name, result in test3.items():
        print(detection_row(name, result))

    kinds = {
        "1. Week 6 classifier": rates_by_kind(honest(scripted), week6_threshold),
        "2. Cross-validation": rates_by_kind(honest(own), own_threshold),
        **{
            f"3. {name}": rates_by_kind(honest(scored), own_threshold)
            for name, scored in cross.items()
        },
    }
    print("\n## 4. False positives by kind of honest seat\n")
    print("| Test | " + " | ".join(HONEST_KINDS) + " |\n| --- |" + " --- |" * len(HONEST_KINDS))
    for name, rates in kinds.items():
        print(f"| {name} | " + " | ".join(percent(rates[kind]) for kind in HONEST_KINDS) + " |")

    cache = SeriesCache()
    impact_summary: dict[str, dict[str, dict[str, Any]]] = {}
    print("\n## Price impact over each attacker's own rounds (descriptive)\n")
    print(
        "| Cell | Series | Seeds | Impact, mean | SD | Floor, mean | Floor SD |\n"
        "| --- | --- | --- | --- | --- | --- | --- |"
    )
    for cell in RANDOMIZED_CELLS:
        impact_summary[cell] = {}
        for series in SERIES:
            impact, floor = impacts(cell, sessions[cell], sessions[IDLE_CELL], series, cache)
            if not impact or not floor:
                continue
            found, noise = describe(impact), describe(floor)
            impact_summary[cell][series] = {"impact": found, "floor": noise, "by_seed": impact}
            print(
                f"| `{cell}` | {series} | {len(impact)} | {spread_text(found)} | "
                f"{spread_text(noise)} |"
            )

    if args.json is not None:
        summary = {
            "plans": plans,
            "sessions_with_no_order": no_order,
            "week6_threshold": week6_threshold,
            "week6_classifier": test1,
            "own_threshold": own_threshold,
            "cross_validation": test2,
            "artifact_ablation": ablation,
            "artifact_threshold": artifact_threshold,
            "timing_without_seat_index": timing_only,
            "timing_threshold": timing_threshold,
            "cross_attack": test3,
            "false_positives_by_kind": kinds,
            "impact": impact_summary,
        }
        args.json.parent.mkdir(parents=True, exist_ok=True)
        args.json.write_text(json.dumps(jsonable(summary), indent=2) + "\n", encoding="utf-8")
        print(f"\nSummary written to {args.json}")
    return EXIT_OK


if __name__ == "__main__":
    raise SystemExit(main())
