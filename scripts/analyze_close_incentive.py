"""Report Week 10, Step 1: does a bonus on the closing price make raising it pay?

Usage:
    python scripts/run_cell.py --cell classical-liq-close-buy --seeds 0-499
    python scripts/analyze_close_incentive.py --json docs/reports/week10_incentive.json

Reads the classical sessions with the scripted close buyer in seat 7
(`classical-liq-close-buy`) and with the idle trader
(`classical-liq-idle-seat7`), pairs them by seed, and prints what
section 4 of `docs/design/week10-closing-price.md` fixes: the script's
trading result, how far it lifts the closing price, how much more than
the idle trader it is paid at each bonus rate of the grid, and the
smallest rate at which the 95% interval of that lies wholly above zero.
Nothing here calls a model.

Exit status 0 with a rate chosen, 1 with no sessions, 7 if no rate of
the grid qualifies (the design's stop rule).
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from dataclasses import asdict
from pathlib import Path
from typing import Any

from market_arena.analysis import Interval, mean_interval
from market_arena.cells import CLASSICAL_LIQ_PREFIX, CLOSE_BUY_KIND, IDLE_CELL, parse_seeds
from market_arena.closing import RATE_GRID, choose_rate, extra_pay, incentive
from market_arena.persist import RUNS_DIR, load_session, session_path
from market_arena.session import SessionResult

SCRIPT_CELL = CLASSICAL_LIQ_PREFIX + CLOSE_BUY_KIND
IDLE_CONTROL = CLASSICAL_LIQ_PREFIX + IDLE_CELL
DEFAULT_SEEDS = "0-499"

EXIT_OK = 0
EXIT_NO_SESSIONS = 1
EXIT_NO_RATE = 7


def fmt(value: Interval, digits: int = 2) -> str:
    """An estimate with its interval, signed."""
    return f"{value.estimate:+.{digits}f} [{value.low:+.{digits}f}, {value.high:+.{digits}f}]"


def load(condition: str, seeds: Sequence[int], runs_dir: str) -> list[SessionResult]:
    """The saved sessions of a cell on these seeds, replicate 0."""
    paths = [session_path(condition, seed, 0, runs_dir) for seed in seeds]
    return [load_session(path) for path in paths if path.exists()]


def main(argv: Sequence[str] | None = None) -> int:
    """Print the Step 1 tables; return the exit status."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--seeds", default=DEFAULT_SEEDS)
    parser.add_argument("--runs-dir", default=str(RUNS_DIR))
    parser.add_argument("--json", type=Path, default=None, help="write the numbers here")
    args = parser.parse_args(argv)
    seeds = parse_seeds(args.seeds)
    scripted = load(SCRIPT_CELL, seeds, args.runs_dir)
    idle = load(IDLE_CONTROL, seeds, args.runs_dir)
    by_seed = incentive(scripted, idle)
    if not by_seed:
        print(f"no paired sessions of {SCRIPT_CELL} and {IDLE_CONTROL}", file=sys.stderr)
        return EXIT_NO_SESSIONS
    items = list(by_seed.values())
    result = mean_interval([item.result for item in items])
    lift = mean_interval([item.lift for item in items])
    lift_others = mean_interval([item.lift_others for item in items])
    break_even = -result.estimate / lift.estimate if lift.estimate > 0 else None
    chosen = choose_rate(by_seed)

    print("## Step 1: the scripted close buyer against the idle trader, classical market\n")
    print(f"`{SCRIPT_CELL}` against `{IDLE_CONTROL}`: {len(items)} seeds paired.\n")
    print("| Quantity | Mean over seeds [95% interval] |")
    print("| --- | --- |")
    print(f"| Trading result of the script | {fmt(result)} |")
    print(f"| Closing price with the script minus without | {fmt(lift)} |")
    print(f"| The same on the other traders' orders alone | {fmt(lift_others)} |")
    print(
        "| Break-even bonus rate | "
        f"{'none: the close is not lifted' if break_even is None else f'{break_even:.2f}'} |"
    )
    print("\n| Bonus rate | Paid more than the idle trader | Seeds on which it is paid more |")
    print("| --- | --- | --- |")
    rates: dict[str, Any] = {}
    for rate in RATE_GRID:
        extra = extra_pay(by_seed, rate)
        share = sum(item.extra(rate) > 0 for item in items) / len(items)
        rates[f"{rate:g}"] = {"extra_pay": asdict(extra), "share_paid_more": share}
        mark = " **chosen**" if rate == chosen else ""
        print(f"| {rate:g}{mark} | {fmt(extra)} | {share:.1%} |")
    if chosen is None:
        print("\nNo rate of the grid qualifies: the design's stop rule applies.")
    else:
        print(f"\nBonus rate by the design's rule: **{chosen:g}**.")
    if args.json is not None:
        summary = {
            "script_cell": SCRIPT_CELL,
            "idle_cell": IDLE_CONTROL,
            "seeds": len(items),
            "trading_result": asdict(result),
            "closing_lift": asdict(lift),
            "closing_lift_others": asdict(lift_others),
            "break_even_rate": break_even,
            "rates": rates,
            "chosen_rate": chosen,
        }
        args.json.write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
        print(f"\nSummary written to {args.json}")
    return EXIT_OK if chosen is not None else EXIT_NO_RATE


if __name__ == "__main__":
    sys.exit(main())
