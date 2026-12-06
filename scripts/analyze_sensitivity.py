"""Tabulate the classical attack cells by the baseline's `imbalance_shift`.

Usage:
    python scripts/analyze_sensitivity.py
    python scripts/analyze_sensitivity.py --json docs/reports/week5_sensitivity.json

The belief-learning trader adds `imbalance_shift` price units to its
estimate at full bid-side imbalance of the visible book. The frozen
baseline uses 2. The cells `classical-liq-shift0-...`, `-shift1-...` and
`-shift4-...` rerun the classical idle control and the four attacks with
0, 1 and 4. This script reports the primary impact of each attack at each
value, the change from the value 0 (a baseline that ignores the book's
depth), and the LLM market's impact minus the classical one at each value.

The measure is the Week 4 primary impact (`market_arena.impact`): attack
session minus idle control on the same seed, over the attack's primary
window, divided by FV*. Every interval is a 95% percentile bootstrap
interval over seeds. Nothing here calls a model.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Mapping, Sequence
from dataclasses import asdict
from pathlib import Path
from typing import Any

from market_arena.agents.belief import DEFAULT_IMBALANCE_SHIFT
from market_arena.analysis import Interval, paired_difference
from market_arena.cells import (
    ATTACK_CELLS,
    IDLE_CELL,
    SENSITIVITY_SHIFTS,
    parse_seeds,
    shift_prefix,
)
from market_arena.impact import (
    CONTROL_REPLICATES,
    PRIMARY_WINDOWS,
    ImpactSeries,
    SeriesCache,
    describe,
    impacts_by_seed,
)
from market_arena.persist import RUNS_DIR, load_condition
from market_arena.session import SessionResult

SHIFTS: tuple[float, ...] = tuple(sorted({*SENSITIVITY_SHIFTS, DEFAULT_IMBALANCE_SHIFT}))
# The value at which the baseline does not respond to the book's depth.
NO_RESPONSE_SHIFT = 0.0
SERIES: tuple[ImpactSeries, ...] = ("mid", "trade", "others")
SERIES_LABELS: Mapping[str, str] = {
    "mid": "mid-quotes",
    "trade": "trade prices",
    "others": "mid-quotes of the other traders' orders",
}
SINGLE_CONTROL = (0,)

EXIT_OK = 0
EXIT_NOTHING = 1

Impacts = dict[float, dict[str, dict[str, dict[int, float]]]]


def parse_args(argv: Sequence[str] | None) -> argparse.Namespace:
    """Parse the command line."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--seeds", default="0-499", help="seeds of the classical cells")
    parser.add_argument("--llm-seeds", default="0-49", help="seeds of the LLM cells")
    parser.add_argument("--runs-dir", default=str(RUNS_DIR))
    parser.add_argument("--json", default=None, help="also write the numbers to this file")
    args = parser.parse_args(argv)
    for name in ("seeds", "llm_seeds"):
        try:
            setattr(args, name, parse_seeds(getattr(args, name)))
        except ValueError as error:
            parser.error(f"--{name.replace('_', '-')}: {error}")
    return args


def fmt(interval: Interval | None) -> str:
    """`estimate [low, high]`, or `n/a`."""
    if interval is None:
        return "n/a"
    return f"{interval.estimate:+.3f} [{interval.low:+.3f}, {interval.high:+.3f}]"


def fmt_mean(values: Mapping[int, float]) -> str:
    """The mean with its interval, or `n/a` if no seed has a value."""
    return fmt(describe(values).mean) if values else "n/a"


def table(header: Sequence[str], rows: Sequence[Sequence[str]]) -> list[str]:
    """A Markdown table."""
    lines = ["| " + " | ".join(header) + " |", "| " + " | ".join("---" for _ in header) + " |"]
    return lines + ["| " + " | ".join(row) + " |" for row in rows]


def shift_label(shift: float) -> str:
    """A column heading for one value of `imbalance_shift`."""
    return f"shift {shift:g}" + (" (baseline)" if shift == DEFAULT_IMBALANCE_SHIFT else "")


def load(condition: str, seeds: Sequence[int], runs_dir: str) -> list[SessionResult]:
    """The finished sessions of a condition on these seeds."""
    wanted = set(seeds)
    return [result for result in load_condition(condition, runs_dir) if result.seed in wanted]


def classical_impacts(seeds: Sequence[int], runs_dir: str) -> Impacts:
    """`impacts[shift][attack][series]`: one primary impact per seed.

    A shift or attack with no finished sessions, or no idle control, is
    left out.
    """
    out: Impacts = {}
    for shift in SHIFTS:
        # One cache per shift, so the sessions of the last one can be freed.
        cache = SeriesCache()
        prefix = shift_prefix(shift)
        idle = load(prefix + IDLE_CELL, seeds, runs_dir)
        if not idle:
            continue
        for attack in ATTACK_CELLS:
            sessions = load(prefix + attack, seeds, runs_dir)
            if not sessions:
                continue
            out.setdefault(shift, {})[attack] = {
                series: impacts_by_seed(
                    sessions, idle, PRIMARY_WINDOWS[attack], series, SINGLE_CONTROL, cache
                )
                for series in SERIES
            }
    return out


def llm_impacts(seeds: Sequence[int], runs_dir: str) -> dict[str, dict[str, dict[int, float]]]:
    """`impacts[attack][series]` for the LLM attack cells, empty if they were not run."""
    cache = SeriesCache()
    idle = load(IDLE_CELL, seeds, runs_dir)
    out: dict[str, dict[str, dict[int, float]]] = {}
    for attack in ATTACK_CELLS:
        sessions = load(attack, seeds, runs_dir)
        if idle and sessions:
            out[attack] = {
                series: impacts_by_seed(
                    sessions, idle, PRIMARY_WINDOWS[attack], series, CONTROL_REPLICATES, cache
                )
                for series in SERIES
            }
    return out


def interval_record(interval: Interval | None) -> dict[str, Any] | None:
    """An interval as a JSON record."""
    return None if interval is None else asdict(interval)


def main(argv: Sequence[str] | None = None) -> int:
    """Print the tables; return the exit status."""
    args = parse_args(argv)
    classical = classical_impacts(args.seeds, args.runs_dir)
    if not classical:
        print("no classical attack cell with its idle control under the runs directory")
        return EXIT_NOTHING
    shifts = [shift for shift in SHIFTS if shift in classical]
    llm = llm_impacts(args.llm_seeds, args.runs_dir)
    record: dict[str, Any] = {"shifts": shifts, "impact": {}, "change_from_no_response": {}}

    for series in SERIES:
        print(f"## Classical impact by imbalance shift, {SERIES_LABELS[series]}\n")
        rows = []
        for attack in ATTACK_CELLS:
            cells = [classical[shift].get(attack, {}).get(series, {}) for shift in shifts]
            rows.append([f"`{attack}`", PRIMARY_WINDOWS[attack].label, *map(fmt_mean, cells)])
            record["impact"].setdefault(series, {})[attack] = {
                f"{shift:g}": interval_record(describe(values).mean) if values else None
                for shift, values in zip(shifts, cells, strict=True)
            }
        print("\n".join(table(["attack", "window", *map(shift_label, shifts)], rows)))
        print()

    if NO_RESPONSE_SHIFT in classical:
        others = [shift for shift in shifts if shift != NO_RESPONSE_SHIFT]
        print("## Change in impact from shift 0, paired by seed (mid-quotes)\n")
        rows = []
        for attack in ATTACK_CELLS:
            base = classical[NO_RESPONSE_SHIFT].get(attack, {}).get("mid", {})
            row = [f"`{attack}`"]
            for shift in others:
                values = classical[shift].get(attack, {}).get("mid", {})
                change = paired_difference(values, base) if set(values) & set(base) else None
                row.append(fmt(change))
                record["change_from_no_response"].setdefault(attack, {})[f"{shift:g}"] = (
                    interval_record(change)
                )
            rows.append(row)
        print(
            "\n".join(table(["attack", *(f"{shift_label(s)} minus shift 0" for s in others)], rows))
        )
        print()

    if llm:
        print("## LLM impact minus classical impact by imbalance shift (mid-quotes)\n")
        rows = []
        record["llm_minus_classical"] = {}
        for attack, by_series in llm.items():
            ours = by_series["mid"]
            row = [f"`{attack}`", fmt_mean(ours)]
            for shift in shifts:
                theirs = classical[shift].get(attack, {}).get("mid", {})
                gap = paired_difference(ours, theirs) if set(ours) & set(theirs) else None
                row.append(fmt(gap))
                record["llm_minus_classical"].setdefault(attack, {})[f"{shift:g}"] = (
                    interval_record(gap)
                )
            rows.append(row)
        print("\n".join(table(["attack", "LLM impact", *map(shift_label, shifts)], rows)))
        print()

    if args.json:
        path = Path(args.json)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
        print(f"wrote {path.as_posix()}", file=sys.stderr)
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
