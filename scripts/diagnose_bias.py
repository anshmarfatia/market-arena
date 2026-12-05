"""Diagnose the upward price bias from saved sessions. No model is called.

Usage:
    python scripts/diagnose_bias.py
    python scripts/diagnose_bias.py --json docs/reports/week3b_diagnosis.json

Prints these Markdown tables:

1. RD of each classical cell at starting cash 2000 and 1000, and the paired
   difference by seed.
2. RD of every cell split by whether FV* is above the prior mean, and
   split into the part shrinkage to the prior explains and the rest.
3. The session mean price regressed on FV* and on the mean of the traders'
   individual estimates.
4. For the LLM cells: who pushes (buy share of orders and of trade
   initiations, endowments run out) and orders and trades by signal rank.

See `market_arena.diagnosis` for what each explanation predicts.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from dataclasses import asdict
from functools import partial
from pathlib import Path
from typing import Any

from market_arena.analysis import Interval, mean_interval, paired_difference, seed_means
from market_arena.cells import CELLS, parse_seeds
from market_arena.diagnosis import (
    Fit,
    estimate_quantile,
    excess_rd,
    flow_by_signal_rank,
    pressure,
    price_regressions,
    rd_by_side,
    shrinkage_rd,
)
from market_arena.metrics import PriceSeries, llm_summary, rd
from market_arena.persist import RUNS_DIR, load_condition
from market_arena.session import SessionResult

# Each classical cell at the frozen starting cash, and its cash-constrained twin.
CASH_PAIRS = (("zi-baseline", "zi-baseline-cash1000"), ("classical", "classical-cash1000"))
DEFAULT_CELLS = ("zi-baseline", "classical", "llm-homog", "llm-mixed")
SERIES: tuple[PriceSeries, ...] = ("trade", "mid")
SERIES_LABEL = {"trade": "trades", "mid": "mid-quotes"}

EXIT_OK = 0
EXIT_NOTHING = 1


def parse_args(argv: Sequence[str] | None) -> argparse.Namespace:
    """Parse the command line."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--cells", nargs="+", choices=sorted(CELLS), default=list(DEFAULT_CELLS))
    parser.add_argument("--seeds", default="0-24", help="for example 0-24 or 0,3,7")
    parser.add_argument("--runs-dir", default=str(RUNS_DIR))
    parser.add_argument("--json", default=None, help="also write the numbers to this file")
    args = parser.parse_args(argv)
    try:
        args.seeds = parse_seeds(args.seeds)
    except ValueError as error:
        parser.error(f"--seeds: {error}")
    return args


def fmt(interval: Interval | None, digits: int = 3) -> str:
    """`estimate [low, high]` with a sign, or `n/a`."""
    if interval is None:
        return "n/a"
    spec = f"+.{digits}f"
    return f"{interval.estimate:{spec}} [{interval.low:{spec}}, {interval.high:{spec}}]"


def share(value: float | None) -> str:
    """A share as a percentage, or `n/a`."""
    return "n/a" if value is None else f"{value:.1%}"


def table(header: Sequence[str], rows: Sequence[Sequence[str]]) -> list[str]:
    """A Markdown table."""
    lines = ["| " + " | ".join(header) + " |", "| " + " | ".join("---" for _ in header) + " |"]
    return lines + ["| " + " | ".join(row) + " |" for row in rows]


def rd_interval(results: Sequence[SessionResult], series: PriceSeries) -> Interval:
    """Mean RD of a cell over seeds."""
    return mean_interval(list(seed_means(results, partial(rd, series=series)).values()))


def cash_rows(cells: dict[str, list[SessionResult]], record: dict[str, Any]) -> list[Sequence[str]]:
    """RD at each starting cash and the paired difference, per pair and series."""
    rows = []
    for rich, poor in CASH_PAIRS:
        if rich not in cells or poor not in cells:
            continue
        for series in SERIES:
            difference = paired_difference(
                seed_means(cells[rich], partial(rd, series=series)),
                seed_means(cells[poor], partial(rd, series=series)),
            )
            record[f"{rich}/{series}"] = asdict(difference)
            rows.append(
                [
                    rich,
                    SERIES_LABEL[series],
                    fmt(rd_interval(cells[poor], series)),
                    fmt(rd_interval(cells[rich], series)),
                    fmt(difference),
                ]
            )
    return rows


def fit_cells(fit: Fit) -> list[str]:
    """Slope and intercept of one fit as table cells."""
    return [fmt(fit.slope, 2), fmt(fit.intercept, 1)]


def main(argv: Sequence[str] | None = None) -> int:
    """Print the tables; return the exit status."""
    args = parse_args(argv)
    wanted = set(args.seeds)
    names = list(dict.fromkeys([*args.cells, *(name for pair in CASH_PAIRS for name in pair)]))
    cells: dict[str, list[SessionResult]] = {}
    for name in names:
        results = [r for r in load_condition(name, args.runs_dir) if r.seed in wanted]
        print(f"{name}: {len(results)} finished sessions", file=sys.stderr)
        if results:
            cells[name] = results
    shown = {name: cells[name] for name in args.cells if name in cells}
    if not shown:
        print("no finished sessions to analyze")
        return EXIT_NOTHING
    record: dict[str, Any] = {"seeds": args.seeds, "cash": {}, "sides": {}, "split": {}, "fits": {}}

    rows = cash_rows(cells, record["cash"])
    if rows:
        print("### RD by starting cash (paired by seed)\n")
        header = ["cell", "prices", "RD at 1000", "RD at 2000", "2000 minus 1000"]
        print("\n".join(table(header, rows)))

    print("\n### RD by the side of FV*\n")
    rows = []
    for name, results in shown.items():
        for series in SERIES:
            sides = rd_by_side(results, series)
            record["sides"][f"{name}/{series}"] = asdict(sides)
            rows.append([name, SERIES_LABEL[series], fmt(sides.at_or_below), fmt(sides.above)])
    print("\n".join(table(["cell", "prices", "FV* at or below 100", "FV* above 100"], rows)))

    print("\n### RD split into shrinkage to the prior and the rest\n")
    rows = []
    for name, results in shown.items():
        shrinkage = mean_interval(list(seed_means(results, shrinkage_rd).values()))
        for series in SERIES:
            excess = mean_interval(
                list(seed_means(results, partial(excess_rd, series=series)).values())
            )
            quantile = mean_interval(
                list(seed_means(results, partial(estimate_quantile, series=series)).values())
            )
            record["split"][f"{name}/{series}"] = {
                "rd": asdict(rd_interval(results, series)),
                "shrinkage": asdict(shrinkage),
                "excess": asdict(excess),
                "estimate_quantile": asdict(quantile),
            }
            rows.append(
                [
                    name,
                    SERIES_LABEL[series],
                    fmt(rd_interval(results, series)),
                    fmt(shrinkage),
                    fmt(excess),
                    f"{quantile.estimate:.2f} [{quantile.low:.2f}, {quantile.high:.2f}]",
                ]
            )
    header = [
        "cell",
        "prices",
        "RD",
        "RD of the mean individual estimate",
        "RD minus that",
        "share of traders with an estimate below the price",
    ]
    print("\n".join(table(header, rows)))

    print("\n### Session mean price regressed on FV* and on the mean individual estimate\n")
    rows = []
    for name, results in shown.items():
        for series in SERIES:
            fits = price_regressions(results, series)
            record["fits"][f"{name}/{series}"] = asdict(fits)
            rows.append(
                [
                    name,
                    SERIES_LABEL[series],
                    *fit_cells(fits.on_benchmark),
                    *fit_cells(fits.on_individual),
                    f"{fits.on_benchmark.r_squared:.3f}",
                ]
            )
    header = [
        "cell",
        "prices",
        "slope on FV*",
        "intercept",
        "slope on individual",
        "intercept",
        "R squared",
    ]
    print("\n".join(table(header, rows)))

    llm_cells = {name: r for name, r in shown.items() if any(llm_summary(x).calls for x in r)}
    record["pressure"] = {name: asdict(pressure(results)) for name, results in shown.items()}
    record["flows"] = {
        name: [asdict(flow) for flow in flow_by_signal_rank(results)]
        for name, results in llm_cells.items()
    }
    print("\n### Buying against selling pressure\n")
    rows = [
        [
            name,
            share(p["buy_order_share"]),
            share(p["buy_initiated_share"]),
            share(p["seats_out_of_lots"]),
            share(p["seats_out_of_cash"]),
        ]
        for name, p in record["pressure"].items()
    ]
    header = [
        "cell",
        "buy share of lots ordered",
        "buy-initiated share of lots traded",
        "seats ending with no lots",
        "seats ending unable to buy one lot",
    ]
    print("\n".join(table(header, rows)))
    for name, flows in record["flows"].items():
        print(f"\n### {name}: lots by signal rank (0 is the lowest signal)\n")
        rows = [
            [
                str(f["rank"]),
                str(f["buy_order_qty"]),
                str(f["sell_order_qty"]),
                str(f["bought"]),
                str(f["sold"]),
                f"{f['bought'] - f['sold']:+d}",
                str(f["rejected_for_cash"]),
                str(f["rejected_for_shares"]),
            ]
            for f in flows
        ]
        header = [
            "rank",
            "buy orders",
            "sell orders",
            "bought",
            "sold",
            "net",
            "rejected for cash",
            "rejected for lots",
        ]
        print("\n".join(table(header, rows)))

    if args.json:
        path = Path(args.json)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
        print(f"\nwrote {path.as_posix()}", file=sys.stderr)
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
