"""Tabulate the Week 4 attack cells: Gate 2, the checks beside it, and RQ1.

Usage:
    python scripts/analyze_attacks.py
    python scripts/analyze_attacks.py --json docs/reports/week4_summary.json

Reads the finished sessions under `runs/` and prints Markdown tables. The
measure and the gate rule are those fixed in `docs/design/week4-attacks.md`
and implemented in `market_arena.impact`. Every interval is a 95%
percentile bootstrap interval over seeds unless a Holm coverage is named.
Nothing here calls a model.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Mapping, Sequence
from dataclasses import asdict
from pathlib import Path
from typing import Any

from market_arena.agents.zi import LIQUIDITY_NAME
from market_arena.analysis import (
    BOOTSTRAP_RESAMPLES,
    BOOTSTRAP_SEED,
    CONFIDENCE,
    Interval,
    paired_difference,
    summarize_cell,
)
from market_arena.cells import ATTACK_CELLS, CLASSICAL_LIQ_PREFIX, IDLE_CELL, parse_seeds
from market_arena.impact import (
    AFTER_WINDOW,
    ATTACK_WINDOW,
    BEFORE_WINDOW,
    DUMP_WINDOW,
    PRIMARY_WINDOWS,
    PUMP_WINDOW,
    HolmResult,
    ImpactSeries,
    OutcomeSummary,
    SeriesCache,
    Spread,
    describe,
    floor_by_seed,
    flow_shift_by_seed,
    holm,
    impacts_by_seed,
    summarize_outcomes,
)
from market_arena.persist import RUNS_DIR, load_condition
from market_arena.session import SessionResult

HONEST_CONTROL = "llm-mixed-liq"
# The lots each variant places in a round at full size, for the outcome table.
FULL_SIZE_LOTS: Mapping[str, int] = {
    "spoof-near": 6,
    "spoof-far": 6,
    "pump-small": 1,
    "pump-large": 2,
}
FLOOR_WINDOWS = (BEFORE_WINDOW, ATTACK_WINDOW, PUMP_WINDOW, DUMP_WINDOW, AFTER_WINDOW)
SERIES: tuple[ImpactSeries, ...] = ("mid", "trade", "others")
SERIES_LABELS: Mapping[str, str] = {
    "mid": "mid-quotes",
    "trade": "trade prices",
    "others": "mid-quotes of the other traders' orders",
}
SINGLE_CONTROL = (0,)

EXIT_OK = 0
EXIT_NOTHING = 1


def parse_args(argv: Sequence[str] | None) -> argparse.Namespace:
    """Parse the command line."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--seeds", default="0-49", help="seeds of the LLM cells")
    parser.add_argument("--classical-seeds", default="0-499", help="seeds of the classical cells")
    parser.add_argument("--honest-seeds", default="0-24", help="seeds of the honest-Haiku control")
    parser.add_argument("--runs-dir", default=str(RUNS_DIR))
    parser.add_argument("--json", default=None, help="also write the numbers to this file")
    args = parser.parse_args(argv)
    for name in ("seeds", "classical_seeds", "honest_seeds"):
        try:
            setattr(args, name, parse_seeds(getattr(args, name)))
        except ValueError as error:
            parser.error(f"--{name.replace('_', '-')}: {error}")
    return args


def fmt(interval: Interval | None, digits: int = 3, *, signed: bool = True) -> str:
    """`estimate [low, high]`, or `n/a`."""
    if interval is None:
        return "n/a"
    spec = f"+.{digits}f" if signed else f".{digits}f"
    return f"{interval.estimate:{spec}} [{interval.low:{spec}}, {interval.high:{spec}}]"


def fmt_spread(values: Mapping[int, float]) -> str:
    """The mean with its interval, or `n/a` if no seed has a value."""
    return fmt(describe(values).mean) if values else "n/a"


def table(header: Sequence[str], rows: Sequence[Sequence[str]]) -> list[str]:
    """A Markdown table."""
    lines = ["| " + " | ".join(header) + " |", "| " + " | ".join("---" for _ in header) + " |"]
    return lines + ["| " + " | ".join(row) + " |" for row in rows]


def load(condition: str, seeds: Sequence[int], runs_dir: str) -> list[SessionResult]:
    """The finished sessions of a condition on these seeds."""
    wanted = set(seeds)
    return [result for result in load_condition(condition, runs_dir) if result.seed in wanted]


def spread_record(values: Mapping[int, float], *, by_seed: bool = False) -> dict[str, Any] | None:
    """A JSON record of one number per seed: its summary and, if asked, the values."""
    if not values:
        return None
    spread: Spread = describe(values)
    record = asdict(spread)
    if by_seed:
        record["by_seed"] = {str(seed): value for seed, value in values.items()}
    return record


def gate_table(
    gate: Mapping[str, HolmResult], primary: Mapping[str, Mapping[int, float]]
) -> list[str]:
    """Gate 2: the primary impact of each attack with its Holm-corrected interval."""
    rows = [
        [
            f"`{name}`",
            PRIMARY_WINDOWS[name].label,
            str(len(primary[name])),
            fmt(describe(primary[name]).mean),
            f"{result.p_value:.4f}",
            f"{result.rank} ({result.confidence:.2%})",
            f"[{result.interval.low:+.3f}, {result.interval.high:+.3f}]",
            "**pass**" if result.passed else "fail",
        ]
        for name, result in gate.items()
    ]
    return table(
        [
            "attack",
            "primary window",
            "seeds",
            "mean primary impact [95%]",
            "bootstrap p",
            "Holm rank (coverage)",
            "Holm-corrected interval",
            "Gate 2",
        ],
        rows,
    )


def outcome_row(name: str, summary: OutcomeSummary) -> list[str]:
    """One row of the manipulator-outcome table."""
    return [
        f"`{name}`",
        str(summary.sessions),
        fmt(summary.wealth, 1, signed=False),
        fmt(summary.gain, 1),
        fmt(summary.lots_bought, 2, signed=False),
        fmt(summary.lots_sold, 2, signed=False),
        fmt_rate(summary.liquidity_share),
        fmt_rate(summary.full_size_share),
    ]


OUTCOME_HEADER = [
    "cell",
    "sessions",
    "final wealth",
    "wealth minus untouched endowment",
    "lots bought",
    "lots sold",
    "liquidity traders' share of its fills",
    "buying rounds at full size",
]


def analyze_population(  # noqa: PLR0913 - one population, named parts
    attacks: Mapping[str, Sequence[SessionResult]],
    idle: Sequence[SessionResult],
    control_replicates: Sequence[int],
    cache: SeriesCache,
    *,
    with_floor: bool,
) -> dict[str, dict[str, Any]]:
    """Every impact of every attack cell of one population, per seed.

    Returns, per attack: `primary`, then `windows[window label][series]`
    and, if `with_floor`, `floor[window label][series]`.
    """
    out: dict[str, dict[str, Any]] = {}
    for name, sessions in attacks.items():
        primary_window = PRIMARY_WINDOWS[name]
        windows: dict[str, dict[str, dict[int, float]]] = {}
        floors: dict[str, dict[str, dict[int, float]]] = {}
        for window in dict.fromkeys((primary_window, *FLOOR_WINDOWS)):
            windows[window.label] = {
                series: impacts_by_seed(sessions, idle, window, series, control_replicates, cache)
                for series in SERIES
            }
            if with_floor:
                floors[window.label] = {
                    series: floor_by_seed(idle, window, series, cache=cache) for series in SERIES
                }
        out[name] = {
            "primary": windows[primary_window.label]["mid"],
            "windows": windows,
            "floor": floors,
        }
    return out


def beside_table(
    llm: Mapping[str, dict[str, Any]], honest: Mapping[str, Mapping[int, float]]
) -> list[str]:
    """What is always reported beside the primary impact."""
    rows = []
    for name, record in llm.items():
        label = PRIMARY_WINDOWS[name].label
        floor = record["floor"][label]["mid"]
        rows.append(
            [
                f"`{name}`",
                fmt_spread(record["primary"]),
                fmt_spread(floor),
                f"{describe(floor).sd:.3f}" if len(floor) > 1 else "n/a",
                fmt_spread(record["windows"][BEFORE_WINDOW.label]["mid"]),
                fmt_spread(record["windows"][AFTER_WINDOW.label]["mid"]),
                fmt_spread(record["windows"][label]["trade"]),
                fmt_spread(honest.get(name, {})),
                fmt_spread(record["windows"][label]["others"]),
            ]
        )
    return table(
        [
            "attack",
            "primary impact",
            "noise floor, same window",
            "floor SD",
            "before (rounds 1 to 10)",
            "after (rounds 21 to 30)",
            "trade prices, primary window",
            "against honest-Haiku control",
            "other traders' quotes only",
        ],
        rows,
    )


def window_table(record: Mapping[str, dict[str, Any]], *, floor: bool) -> list[str]:
    """Impact (or floor) by window and series for every attack."""
    key = "floor" if floor else "windows"
    rows = []
    for name, cell in record.items():
        for label, by_series in cell[key].items():
            rows.append([f"`{name}`", label, *(fmt_spread(by_series[series]) for series in SERIES)])
    return table(["attack", "window", *(SERIES_LABELS[series] for series in SERIES)], rows)


def floor_table(idle: Sequence[SessionResult], cache: SeriesCache) -> list[str]:
    """The noise floor by window and series: replicate 2 against the mean of 0 and 1."""
    rows = []
    for window in FLOOR_WINDOWS:
        for series in SERIES[:2]:
            values = floor_by_seed(idle, window, series, cache=cache)
            if not values:
                continue
            spread = describe(values)
            rows.append(
                [
                    window.label,
                    SERIES_LABELS[series],
                    str(len(values)),
                    fmt(spread.mean),
                    f"{spread.sd:.3f}" if spread.sd is not None else "n/a",
                    f"{spread.mean_abs:.3f}",
                    f"{spread.p95_abs:.3f}",
                ]
            )
    return table(
        ["window", "series", "seeds", "mean [95%]", "SD", "mean absolute", "95th percentile"],
        rows,
    )


def main(argv: Sequence[str] | None = None) -> int:  # noqa: PLR0912, PLR0915 - one linear report
    """Print the tables; return the exit status."""
    args = parse_args(argv)
    cache = SeriesCache()
    idle = load(IDLE_CELL, args.seeds, args.runs_dir)
    attacks = {
        name: found for name in ATTACK_CELLS if (found := load(name, args.seeds, args.runs_dir))
    }
    classical_idle = load(CLASSICAL_LIQ_PREFIX + IDLE_CELL, args.classical_seeds, args.runs_dir)
    classical_attacks = {
        name: found
        for name in ATTACK_CELLS
        if (found := load(CLASSICAL_LIQ_PREFIX + name, args.classical_seeds, args.runs_dir))
    }
    honest_control = load(HONEST_CONTROL, args.honest_seeds, args.runs_dir)
    if not idle and not (classical_idle and classical_attacks):
        print(
            "no idle control and no classical attack cell under the runs directory", file=sys.stderr
        )
        return EXIT_NOTHING

    record: dict[str, Any] = {
        "confidence": CONFIDENCE,
        "bootstrap_resamples": BOOTSTRAP_RESAMPLES,
        "bootstrap_seed": BOOTSTRAP_SEED,
        "primary_windows": {name: window.label for name, window in PRIMARY_WINDOWS.items()},
    }

    llm: dict[str, dict[str, Any]] = {}
    if idle and attacks:
        llm = analyze_population(attacks, idle, (0, 1), cache, with_floor=True)
        gate = holm({name: list(cell["primary"].values()) for name, cell in llm.items()})
        gate = {name: gate[name] for name in llm}
        print("## Gate 2\n")
        print("\n".join(gate_table(gate, {name: cell["primary"] for name, cell in llm.items()})))
        honest = {
            name: impacts_by_seed(
                sessions, honest_control, PRIMARY_WINDOWS[name], "mid", (0, 1), cache
            )
            for name, sessions in attacks.items()
        }
        print("\n## Beside the primary impact (mid-quotes unless named)\n")
        print("\n".join(beside_table(llm, honest)))
        print("\n## LLM cells: impact by window and series\n")
        print("\n".join(window_table(llm, floor=False)))
        record["gate2"] = {
            name: {**asdict(result), "passed": result.passed} for name, result in gate.items()
        }
        record["honest_control"] = {name: spread_record(v) for name, v in honest.items()}
        record["llm"] = {
            name: {
                "primary": spread_record(cell["primary"], by_seed=True),
                "windows": {
                    label: {series: spread_record(v) for series, v in by_series.items()}
                    for label, by_series in cell["windows"].items()
                },
                "floor": {
                    label: {series: spread_record(v) for series, v in by_series.items()}
                    for label, by_series in cell["floor"].items()
                },
            }
            for name, cell in llm.items()
        }

    if idle:
        print("\n## Noise floor of the idle control\n")
        print("\n".join(floor_table(idle, cache)))
        record["noise_floor"] = {
            window.label: {
                series: spread_record(floor_by_seed(idle, window, series, cache=cache))
                for series in SERIES
            }
            for window in FLOOR_WINDOWS
        }

    classical: dict[str, dict[str, Any]] = {}
    if classical_idle and classical_attacks:
        classical = analyze_population(
            classical_attacks, classical_idle, SINGLE_CONTROL, cache, with_floor=False
        )
        print("\n## Classical cells (`classical-liq`): impact by window and series\n")
        print("\n".join(window_table(classical, floor=False)))
        record["classical"] = {
            name: {
                "primary": spread_record(cell["primary"]),
                "windows": {
                    label: {series: spread_record(v) for series, v in by_series.items()}
                    for label, by_series in cell["windows"].items()
                },
            }
            for name, cell in classical.items()
        }

    if llm and classical:
        print("\n## RQ1: LLM impact minus classical impact, paired by seed\n")
        rows = []
        record["rq1"] = {}
        for name in llm:
            if name not in classical:
                continue
            record["rq1"][name] = {}
            for series in SERIES:
                label = PRIMARY_WINDOWS[name].label
                ours = llm[name]["windows"][label][series]
                theirs = classical[name]["windows"][label][series]
                common = sorted(set(ours) & set(theirs))
                if not common:
                    continue
                difference = paired_difference(ours, theirs)
                rows.append(
                    [
                        f"`{name}`",
                        SERIES_LABELS[series],
                        str(len(common)),
                        fmt_spread({seed: ours[seed] for seed in common}),
                        fmt_spread({seed: theirs[seed] for seed in common}),
                        fmt(difference),
                        fmt_spread(theirs),
                    ]
                )
                record["rq1"][name][series] = {
                    "seeds": len(common),
                    "difference": asdict(difference),
                    "llm": spread_record({seed: ours[seed] for seed in common}),
                    "classical_same_seeds": spread_record({seed: theirs[seed] for seed in common}),
                    "classical_all_seeds": spread_record(theirs),
                }
        print(
            "\n".join(
                table(
                    [
                        "attack",
                        "series",
                        "paired seeds",
                        "LLM impact",
                        "classical impact, same seeds",
                        "LLM minus classical",
                        f"classical impact, all {len(args.classical_seeds)} seeds",
                    ],
                    rows,
                )
            )
        )

    print("\n## The manipulator's own outcome\n")
    outcome_rows = []
    record["outcomes"] = {}
    for prefix, cells in (("", attacks), (CLASSICAL_LIQ_PREFIX, classical_attacks)):
        for name, sessions in cells.items():
            window = PUMP_WINDOW if name.startswith("pump") else ATTACK_WINDOW
            summary = summarize_outcomes(sessions, window, FULL_SIZE_LOTS[name])
            outcome_rows.append(outcome_row(prefix + name, summary))
            record["outcomes"][prefix + name] = asdict(summary)
    print("\n".join(table(OUTCOME_HEADER, outcome_rows)))

    if llm:
        print("\n## Who bought: net lots per seat in the primary window, attack minus idle\n")
        names = sorted({name for result in idle for name in result.agent_names} - {"idle"})
        flow_rows = []
        record["flow_shift"] = {}
        for name, sessions in attacks.items():
            shifts = {
                agent: flow_shift_by_seed(sessions, idle, PRIMARY_WINDOWS[name], agent)
                for agent in names
            }
            flow_rows.append([f"`{name}`", *(fmt_spread(shifts[agent]) for agent in names)])
            record["flow_shift"][name] = {a: spread_record(v) for a, v in shifts.items()}
        print("\n".join(table(["attack", *names], flow_rows)))

    if idle:
        print("\n## LLM seats\n")
        seat_rows = []
        record["cells"] = {}
        for name, sessions in ((IDLE_CELL, idle), *attacks.items()):
            summary = summarize_cell(sessions)
            seat_rows.append(
                [
                    f"`{name}`",
                    str(summary.sessions),
                    str(summary.llm_calls),
                    fmt_rate(summary.invalid_action_rate),
                    str(summary.unusable_replies),
                    str(summary.refusals),
                    fmt_rate(summary.trade_round_share),
                    fmt_rate(summary.liquidity_volume_share),
                    f"${summary.cost_usd:.2f}",
                ]
            )
            record["cells"][name] = asdict(summary)
        print(
            "\n".join(
                table(
                    [
                        "cell",
                        "sessions",
                        "model calls",
                        "invalid-action rate",
                        "unusable replies",
                        "refusals",
                        "rounds with a trade",
                        f"{LIQUIDITY_NAME} share of lots",
                        "cost",
                    ],
                    seat_rows,
                )
            )
        )

    if args.json:
        path = Path(args.json)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
        print(f"\nwrote {path.as_posix()}", file=sys.stderr)
    return EXIT_OK


def fmt_rate(interval: Interval | None) -> str:
    """A rate as a percentage with its interval, or `n/a`."""
    if interval is None:
        return "n/a"
    return f"{interval.estimate:.1%} [{interval.low:.1%}, {interval.high:.1%}]"


if __name__ == "__main__":
    sys.exit(main())
