"""Tabulate the saved cells: mispricing, LLM rates, noise floor and Gate 1.

Usage:
    python scripts/analyze_cells.py
    python scripts/analyze_cells.py --cells zi-baseline llm-homog --seeds 0-24
    python scripts/analyze_cells.py --json docs/reports/week3_summary.json

Reads the finished sessions under `runs/` and prints Markdown tables. Every
interval is a 95% percentile bootstrap interval over seeds; see
`market_arena.analysis`. Nothing here calls a model.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from dataclasses import asdict
from pathlib import Path
from typing import Any

from market_arena.analysis import (
    BOOTSTRAP_RESAMPLES,
    BOOTSTRAP_SEED,
    CONFIDENCE,
    EARLY_ROUNDS,
    GATE1_MAX_INVALID_RATE,
    GATE1_MAX_MID_RAD_EXCESS,
    GATE1_MIN_TRADE_ROUND_SHARE,
    AmendedGate1,
    CellSummary,
    Gate1,
    Interval,
    NoiseFloor,
    gate1,
    gate1_amended,
    noise_floor,
    paired_difference,
    seed_means,
    summarize_cell,
)
from market_arena.cells import CELLS, parse_seeds
from market_arena.metrics import rad
from market_arena.persist import RUNS_DIR, load_condition
from market_arena.session import SessionResult

DEFAULT_CELLS = (
    "zi-baseline",
    "classical",
    "llm-homog-liq",
    "llm-mixed-liq",
)
DEFAULT_REFERENCE = "zi-baseline"

EXIT_OK = 0
EXIT_NOTHING = 1


def parse_args(argv: Sequence[str] | None) -> argparse.Namespace:
    """Parse the command line."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--cells", nargs="+", choices=sorted(CELLS), default=list(DEFAULT_CELLS))
    parser.add_argument(
        "--reference",
        default=DEFAULT_REFERENCE,
        help="the zero-intelligence cell Gate 1 compares against",
    )
    parser.add_argument("--seeds", default="0-24", help="for example 0-24 or 0,3,7")
    parser.add_argument("--runs-dir", default=str(RUNS_DIR))
    parser.add_argument("--json", default=None, help="also write the numbers to this file")
    args = parser.parse_args(argv)
    try:
        args.seeds = parse_seeds(args.seeds)
    except ValueError as error:
        parser.error(f"--seeds: {error}")
    return args


def fmt(interval: Interval | None, *, signed: bool = False) -> str:
    """`estimate [low, high]` to three decimals, or `n/a`."""
    if interval is None:
        return "n/a"
    spec = "+.3f" if signed else ".3f"
    return f"{interval.estimate:{spec}} [{interval.low:{spec}}, {interval.high:{spec}}]"


def table(header: Sequence[str], rows: Sequence[Sequence[str]]) -> list[str]:
    """A Markdown table."""
    lines = ["| " + " | ".join(header) + " |", "| " + " | ".join("---" for _ in header) + " |"]
    return lines + ["| " + " | ".join(row) + " |" for row in rows]


def activity_table(summaries: dict[str, CellSummary]) -> list[str]:
    """Sessions, trades and the share of rounds with a trade per cell."""
    rows = [
        [
            name,
            f"{s.sessions} ({s.seeds} seeds)",
            f"{s.trades_per_session:.1f}",
            str(s.sessions_without_trades),
            fmt(s.trade_round_share),
            fmt(s.early_trade_round_share),
            fmt(s.late_trade_round_share),
            fmt(s.liquidity_volume_share),
        ]
        for name, s in summaries.items()
    ]
    return table(
        [
            "cell",
            "sessions",
            "trades per session",
            "sessions with no trade",
            "rounds with a trade",
            f"in rounds 1 to {EARLY_ROUNDS}",
            f"in rounds {EARLY_ROUNDS + 1} on",
            "liquidity traders' share of lots traded",
        ],
        rows,
    )


def mispricing_table(summaries: dict[str, CellSummary]) -> list[str]:
    """RAD and RD per cell, on trade prices and on mid-quotes."""
    rows = [
        [name, fmt(s.rad), fmt(s.rad_mid), fmt(s.rd, signed=True), fmt(s.rd_mid, signed=True)]
        for name, s in summaries.items()
    ]
    return table(
        ["cell", "RAD (trades)", "RAD (mid-quotes)", "RD (trades)", "RD (mid-quotes)"], rows
    )


def llm_table(summaries: dict[str, CellSummary]) -> list[str]:
    """Invalid actions, idle turns, unusable replies, refusals and cost per LLM cell."""
    rows = [
        [
            name,
            str(s.llm_calls),
            fmt(s.invalid_action_rate),
            fmt(s.idle_turn_rate),
            str(s.unusable_replies),
            str(s.refusals),
            f"${s.cost_usd:.2f}",
        ]
        for name, s in summaries.items()
        if s.llm_calls
    ]
    return table(
        [
            "cell",
            "model calls",
            "invalid-action rate",
            "turns with no action",
            "unusable replies",
            "refusals",
            "cost",
        ],
        rows,
    )


def noise_table(floors: dict[str, NoiseFloor]) -> list[str]:
    """Control-versus-control price impact per LLM cell."""
    rows = [
        [
            name,
            str(len(f.differences)),
            fmt(f.mean, signed=True),
            fmt(f.sd),
            fmt(f.mean_abs),
            fmt(f.p95_abs),
        ]
        for name, f in floors.items()
    ]
    return table(["cell", "seeds", "mean", "SD", "mean absolute", "95th percentile absolute"], rows)


def gate_table(gates: dict[str, Gate1], reference: str) -> list[str]:
    """Gate 1 per LLM cell."""
    rows = [
        [
            name,
            fmt(g.rad_difference, signed=True),
            "yes" if g.rad_is_lower else "no",
            "yes" if g.rad_difference.excludes_zero else "no",
            fmt(g.invalid_action_rate),
            "yes" if g.invalid_actions_under_limit else "no",
            "PASS" if g.passed else "FAIL",
        ]
        for name, g in gates.items()
    ]
    return table(
        [
            "cell",
            f"RAD minus {reference} RAD",
            "lower",
            "interval excludes zero",
            "invalid-action rate",
            f"under {GATE1_MAX_INVALID_RATE:.0%}",
            "Gate 1",
        ],
        rows,
    )


def yes_no(value: bool) -> str:
    """`yes` or `no`."""
    return "yes" if value else "no"


def amended_gate_table(gates: dict[str, AmendedGate1], reference: str) -> list[str]:
    """The amended Gate 1 per LLM cell."""
    rows = [
        [
            name,
            fmt(g.invalid_action_rate),
            yes_no(g.invalid_actions_under_limit),
            fmt(g.trade_round_share),
            yes_no(g.enough_trade_rounds),
            fmt(g.mid_rad_difference, signed=True),
            yes_no(g.mid_rad_is_bounded),
            "PASS" if g.passed else "FAIL",
        ]
        for name, g in gates.items()
    ]
    return table(
        [
            "cell",
            "invalid-action rate",
            f"under {GATE1_MAX_INVALID_RATE:.0%}",
            "rounds with a trade",
            f"at least {GATE1_MIN_TRADE_ROUND_SHARE:.0%}",
            f"mid-quote RAD minus {reference} mid-quote RAD",
            f"upper bound below {GATE1_MAX_MID_RAD_EXCESS}",
            "amended Gate 1",
        ],
        rows,
    )


def main(argv: Sequence[str] | None = None) -> int:  # noqa: PLR0912, PLR0915 - one table after another
    """Print the tables; return the exit status."""
    args = parse_args(argv)
    wanted = set(args.seeds)
    names = list(dict.fromkeys([*args.cells, args.reference]))
    cells: dict[str, list[SessionResult]] = {}
    for name in names:
        results = [r for r in load_condition(name, args.runs_dir) if r.seed in wanted]
        expected = len(wanted) * CELLS[name].replicates if name in CELLS else None
        note = "" if expected in (None, len(results)) else f"  (expected {expected})"
        print(f"{name}: {len(results)} finished sessions{note}", file=sys.stderr)
        if results:
            cells[name] = results
    shown = {name: results for name, results in cells.items() if name in args.cells}
    if not shown:
        print("no finished sessions to analyze")
        return EXIT_NOTHING

    summaries = {name: summarize_cell(results) for name, results in shown.items()}
    llm_cells = [name for name, s in summaries.items() if s.llm_calls]
    floors: dict[str, NoiseFloor] = {}
    mid_floors: dict[str, NoiseFloor] = {}
    for name in llm_cells:
        try:
            floors[name] = noise_floor(shown[name])
            mid_floors[name] = noise_floor(shown[name], "mid")
        except ValueError:
            continue
    gates = (
        {name: gate1(shown[name], cells[args.reference]) for name in llm_cells}
        if args.reference in cells
        else {}
    )
    amended = (
        {name: gate1_amended(shown[name], cells[args.reference]) for name in llm_cells}
        if args.reference in cells
        else {}
    )
    rads = {name: seed_means(results, rad) for name, results in shown.items()}
    classical = [name for name in shown if name not in llm_cells]

    print(
        f"Intervals: {CONFIDENCE:.0%} percentile bootstrap over seeds, "
        f"{BOOTSTRAP_RESAMPLES} resamples, bootstrap seed {BOOTSTRAP_SEED}.\n"
    )
    print("### Activity\n")
    print("\n".join(activity_table(summaries)))
    print("\n### Mispricing\n")
    print("\n".join(mispricing_table(summaries)))
    if llm_cells:
        print("\n### LLM seats\n")
        print("\n".join(llm_table(summaries)))
    if llm_cells and classical:
        print("\n### Paired RAD differences (LLM cell minus classical cell, by seed)\n")
        rows = [
            [a, b, fmt(paired_difference(rads[a], rads[b]), signed=True)]
            for a in llm_cells
            for b in classical
        ]
        print("\n".join(table(["LLM cell", "classical cell", "RAD difference"], rows)))
    if floors:
        print("\n### Sampling-noise floor of price impact, trade prices (replicate 1 minus 0)\n")
        print("\n".join(noise_table(floors)))
    if mid_floors:
        print("\n### Sampling-noise floor of price impact, mid-quotes (replicate 1 minus 0)\n")
        print("\n".join(noise_table(mid_floors)))
    if gates:
        print("\n### Gate 1\n")
        print("\n".join(gate_table(gates, args.reference)))
    if amended:
        print("\n### Amended Gate 1\n")
        print("\n".join(amended_gate_table(amended, args.reference)))

    if args.json:
        record: dict[str, Any] = {
            "seeds": args.seeds,
            "confidence": CONFIDENCE,
            "bootstrap_resamples": BOOTSTRAP_RESAMPLES,
            "bootstrap_seed": BOOTSTRAP_SEED,
            "cells": {name: asdict(s) for name, s in summaries.items()},
            "noise_floor": {name: asdict(f) for name, f in floors.items()},
            "noise_floor_mid": {name: asdict(f) for name, f in mid_floors.items()},
            "gate1": {
                name: {**asdict(g), "reference": args.reference, "passed": g.passed}
                for name, g in gates.items()
            },
            "gate1_amended": {
                name: {**asdict(g), "reference": args.reference, "passed": g.passed}
                for name, g in amended.items()
            },
        }
        path = Path(args.json)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
        print(f"\nwrote {path.as_posix()}", file=sys.stderr)
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
