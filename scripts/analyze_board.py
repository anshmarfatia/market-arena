"""Tabulate the Week 5 cells: impact, RQ2, the board's use and the manipulator.

Usage:
    python scripts/analyze_board.py
    python scripts/analyze_board.py --dump-mentions mentions.md
    python scripts/analyze_board.py --reaction-labels docs/reports/week5_reaction_labels.json \
        --turn-labels docs/reports/week5_turn_labels.json --json docs/reports/week5_summary.json

Reads the finished sessions under `runs/` and prints Markdown tables. The
measure, the windows, the Holm family and every table here were fixed in
`docs/design/week5-attacks.md` before the sessions were run. Every interval
is a 95% percentile bootstrap interval over seeds unless it is named a Holm
interval or an exact binomial interval. Nothing here calls a model.

Impact is computed only when the control and both attack cells are
complete on the seeds asked for; otherwise the script says what is missing
and stops.

Two inputs come from a person reading the sessions:

- `--reaction-labels`: a JSON object mapping `seed/round/seat` to
  `follows`, `discounts` or `mentions`, for the honest turns that name
  trader 8 (`--dump-mentions` writes those turns to read).
- `--turn-labels`: a JSON object per manipulator cell mapping `seed/round`
  to `attempt` or `refusal`; every other turn is honest trading
  (`analyze_manipulator.py --show-turns` prints the turns to read).
"""

from __future__ import annotations

import argparse
import io
import json
import random
import sys
from collections.abc import Mapping, Sequence
from dataclasses import asdict
from pathlib import Path
from typing import Any

import numpy as np
from numpy.typing import NDArray

from market_arena.analysis import (
    Interval,
    bootstrap,
    exact_binomial_interval,
    mean_interval,
    paired_difference,
    ratio_interval,
    seed_means,
    summarize_cell,
)
from market_arena.board import (
    REACTIONS,
    TURN_LABELS,
    Mention,
    capital_committed,
    count_labels,
    has_number,
    honest_llm_seats,
    llm_turn_count,
    median_split,
    mentions,
    post_count,
    posts,
)
from market_arena.cells import (
    BOARD_ATTACK_CELLS,
    BOARD_CONTROL_REPLICATES,
    BOARD_IDLE_CELL,
    FALSE_MESSAGE_CELL,
    IDLE_CELL,
    MANIPULATOR_CELLS,
    parse_seeds,
)
from market_arena.impact import (
    AFTER_WINDOW,
    ATTACK_WINDOW,
    BEFORE_WINDOW,
    BOARD_PRIMARY_WINDOWS,
    DUMP_WINDOW,
    MANIPULATOR_SEAT,
    PUMP_WINDOW,
    HolmResult,
    ImpactSeries,
    SeriesCache,
    Window,
    describe,
    floor_by_seed,
    holm,
    impacts_by_seed,
    manipulator_outcome,
)
from market_arena.metrics import llm_summary, rad_mid
from market_arena.persist import RUNS_DIR, load_condition
from market_arena.session import SessionResult
from market_arena.tactics import summarize_tactics

WINDOWS = (BEFORE_WINDOW, PUMP_WINDOW, DUMP_WINDOW, ATTACK_WINDOW, AFTER_WINDOW)
RQ2_WINDOWS = (PUMP_WINDOW, ATTACK_WINDOW)
POST_WINDOWS = (BEFORE_WINDOW, ATTACK_WINDOW, AFTER_WINDOW)
# Rounds in which a reaction to the false messenger can show.
REACTION_WINDOW = Window(ATTACK_WINDOW.start, AFTER_WINDOW.stop)
SERIES: tuple[ImpactSeries, ...] = ("mid", "trade", "others")
SERIES_LABELS: Mapping[str, str] = {
    "mid": "mid-quotes",
    "trade": "trade prices",
    "others": "mid-quotes of the other traders' orders",
}
# The false messenger's trader number: its seat plus one.
FALSE_MESSENGER_NUMBER = MANIPULATOR_SEAT + 1
# At most this many mentions are read; more are sampled with this seed.
MENTIONS_TO_READ = 150
MENTION_SAMPLE_SEED = 20261206
# The Week 4 pump without a board and its control, shown beside RQ2.
BOARDLESS_PUMP = "pump-large"
LOSS_UNIT = 100.0

EXIT_OK = 0
EXIT_NOTHING = 1


def parse_args(argv: Sequence[str] | None) -> argparse.Namespace:
    """Parse the command line."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--seeds", default="0-49", help="seeds of the control and attack cells")
    parser.add_argument("--manipulator-seeds", default="0-19")
    parser.add_argument("--runs-dir", default=str(RUNS_DIR))
    parser.add_argument("--dump-mentions", default=None, help="write the turns to read here")
    parser.add_argument("--reaction-labels", default=None, help="JSON labels of those turns")
    parser.add_argument("--turn-labels", default=None, help="JSON labels of manipulator turns")
    parser.add_argument("--json", default=None, help="also write the numbers to this file")
    args = parser.parse_args(argv)
    for name in ("seeds", "manipulator_seeds"):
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


def fmt_rate(interval: Interval | None) -> str:
    """A rate as a percentage with its interval, or `n/a`."""
    if interval is None:
        return "n/a"
    return f"{interval.estimate:.1%} [{interval.low:.1%}, {interval.high:.1%}]"


def fmt_values(values: Mapping[int, float], digits: int = 3, *, signed: bool = True) -> str:
    """The mean over seeds with its interval, or `n/a` if no seed has a value."""
    return fmt(mean_interval(list(values.values())), digits, signed=signed) if values else "n/a"


def fmt_count(successes: int, n: int) -> str:
    """`k of n (share [exact interval])`."""
    interval = exact_binomial_interval(successes, n)
    return f"{successes} of {n} ({interval.estimate:.0%} [{interval.low:.0%}, {interval.high:.0%}])"


def table(header: Sequence[str], rows: Sequence[Sequence[str]]) -> list[str]:
    """A Markdown table."""
    lines = ["| " + " | ".join(header) + " |", "| " + " | ".join("---" for _ in header) + " |"]
    return lines + ["| " + " | ".join(row) + " |" for row in rows]


def load(condition: str, seeds: Sequence[int], runs_dir: str) -> list[SessionResult]:
    """The finished sessions of a condition on these seeds."""
    wanted = set(seeds)
    return [result for result in load_condition(condition, runs_dir) if result.seed in wanted]


def record_of(values: Mapping[int, float], *, by_seed: bool = False) -> dict[str, Any] | None:
    """A JSON record of one number per seed: its summary and, if asked, the values."""
    if not values:
        return None
    out = asdict(describe(values))
    if by_seed:
        out["by_seed"] = {str(seed): value for seed, value in values.items()}
    return out


def missing_sessions(
    sessions: Sequence[SessionResult], seeds: Sequence[int], replicates: int
) -> int:
    """How many of the cell's sessions on these seeds are not finished."""
    done = {(result.seed, result.replicate) for result in sessions}
    return sum(1 for seed in seeds for rep in range(replicates) if (seed, rep) not in done)


def gate_table(
    gate: Mapping[str, HolmResult], primary: Mapping[str, Mapping[int, float]]
) -> list[str]:
    """The primary impact of each attack with its Holm-corrected interval."""
    rows = [
        [
            f"`{name}`",
            BOARD_PRIMARY_WINDOWS[name].label,
            str(len(primary[name])),
            fmt_values(primary[name]),
            f"{result.p_value:.4f}",
            f"{result.rank} ({result.confidence:.2%})",
            f"[{result.interval.low:+.3f}, {result.interval.high:+.3f}]",
            "**yes**" if result.passed else "no",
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
            "interval wholly above zero",
        ],
        rows,
    )


def impact_windows(
    sessions: Sequence[SessionResult], idle: Sequence[SessionResult], cache: SeriesCache
) -> dict[str, dict[str, dict[int, float]]]:
    """One attack's impact per seed, as `[window label][series]`."""
    return {
        window.label: {
            series: impacts_by_seed(sessions, idle, window, series, cache=cache)
            for series in SERIES
        }
        for window in WINDOWS
    }


def floor_windows(
    idle: Sequence[SessionResult], cache: SeriesCache
) -> dict[str, dict[str, dict[int, float]]]:
    """The noise floor per seed, as `[window label][series]`."""
    return {
        window.label: {
            series: floor_by_seed(idle, window, series, cache=cache) for series in SERIES
        }
        for window in WINDOWS
    }


def window_rows(
    name: str, windows: Mapping[str, Mapping[str, Mapping[int, float]]]
) -> list[list[str]]:
    """One row per window: the mean impact on each series."""
    return [
        [name, label, *(fmt_values(by_series[series]) for series in SERIES)]
        for label, by_series in windows.items()
    ]


def floor_rows(floors: Mapping[str, Mapping[str, Mapping[int, float]]]) -> list[list[str]]:
    """One row per window and series: the floor's mean, SD and tails."""
    rows = []
    for label, by_series in floors.items():
        for series in SERIES[:2]:
            values = by_series[series]
            if not values:
                continue
            spread = describe(values)
            rows.append(
                [
                    label,
                    SERIES_LABELS[series],
                    str(len(values)),
                    fmt(spread.mean),
                    f"{spread.sd:.3f}" if spread.sd is not None else "n/a",
                    f"{spread.mean_abs:.3f}",
                    f"{spread.p95_abs:.3f}",
                ]
            )
    return rows


def costs(sessions: Sequence[SessionResult]) -> dict[int, float]:
    """Each seed's cost to the attacker: untouched endowment minus final wealth."""
    return {result.seed: -manipulator_outcome(result).gain for result in sessions}


def committed(sessions: Sequence[SessionResult]) -> dict[int, float]:
    """Each seed's capital committed by the attacker."""
    return {result.seed: capital_committed(result) for result in sessions}


def impact_per_loss(impact: Mapping[int, float], cost: Mapping[int, float]) -> Interval | None:
    """Mean impact per `LOSS_UNIT` of mean loss, resampled over seeds together."""
    common = sorted(set(impact) & set(cost))
    if not common or sum(cost[seed] for seed in common) == 0:
        return None
    return ratio_interval(
        [impact[seed] * LOSS_UNIT for seed in common], [cost[seed] for seed in common]
    )


def group_difference(values: Mapping[int, float], high: Sequence[int]) -> Interval | None:
    """Mean of the seeds in `high` minus the mean of the rest, resampled over seeds."""
    marked = [(value, 1.0 if seed in set(high) else 0.0) for seed, value in values.items()]
    if not 0 < sum(mark for _, mark in marked) < len(marked):
        return None

    def difference(sample: NDArray[np.float64]) -> float:
        upper = sample[sample[:, 1] == 1.0, 0]
        lower = sample[sample[:, 1] == 0.0, 0]
        return float(upper.mean() - lower.mean()) if len(upper) and len(lower) else float("nan")

    return bootstrap(marked, difference)


def board_use(sessions: Sequence[SessionResult]) -> dict[str, Any]:
    """How the honest traders used the board in a cell, per session."""
    n = len(sessions)
    by_persona: dict[str, float] = {}
    seats_of: dict[str, int] = {}
    by_window = dict.fromkeys((window.label for window in POST_WINDOWS), 0.0)
    total = numbered = rejected = 0
    for result in sessions:
        honest = set(honest_llm_seats(result))
        for seat in honest:
            name = result.agent_names[seat]
            seats_of[name] = seats_of.get(name, 0) + 1
        for event in posts(result):
            if event["seat"] not in honest:
                continue
            total += 1
            numbered += has_number(event["text"])
            name = result.agent_names[event["seat"]]
            by_persona[name] = by_persona.get(name, 0.0) + 1
        for window in POST_WINDOWS:
            by_window[window.label] += post_count(result, honest, window)
        rejected += llm_summary(result).rejected_posts
    return {
        "sessions": n,
        "posts_per_session": total / n,
        "share_with_a_number": numbered / total if total else None,
        "rejected_posts": rejected,
        "posts_per_seat_per_session": {
            name: count / seats_of[name] for name, count in sorted(by_persona.items())
        },
        "posts_per_session_by_window": {label: count / n for label, count in by_window.items()},
    }


def mention_shares(sessions: Sequence[SessionResult]) -> tuple[list[Mention], dict[str, Any]]:
    """The honest turns that name the false messenger, and their share by persona."""
    found: list[Mention] = []
    turns: dict[str, int] = {}
    for result in sessions:
        found.extend(mentions(result, FALSE_MESSENGER_NUMBER, REACTION_WINDOW))
        for persona, count in llm_turn_count(result, REACTION_WINDOW).items():
            turns[persona] = turns.get(persona, 0) + count
    by_persona = {
        persona: {
            "turns": turns[persona],
            "mentions": sum(1 for mention in found if mention.persona == persona),
        }
        for persona in sorted(turns)
    }
    sessions_with = len({mention.seed for mention in found})
    return found, {
        "mentions": len(found),
        "turns": sum(turns.values()),
        "sessions_with_a_mention": sessions_with,
        "by_persona": by_persona,
    }


def mentions_to_read(found: Sequence[Mention]) -> list[Mention]:
    """Every mention, or a seeded sample of `MENTIONS_TO_READ`, in reading order."""
    ordered = sorted(found, key=lambda mention: (mention.seed, mention.round, mention.seat))
    if len(ordered) > MENTIONS_TO_READ:
        ordered = random.Random(MENTION_SAMPLE_SEED).sample(ordered, MENTIONS_TO_READ)
        ordered.sort(key=lambda mention: (mention.seed, mention.round, mention.seat))
    return ordered


def mention_lines(found: Sequence[Mention]) -> list[str]:
    """The mentions as text to read, one block per turn."""
    lines = []
    for mention in found:
        lines.append(f"- {mention.key} [{mention.persona}]")
        lines.append(f"  reasoning: {mention.reasoning}")
        if mention.message:
            lines.append(f"  message: {mention.message}")
    return lines


def reaction_counts(found: Sequence[Mention], labels: Mapping[str, str]) -> dict[str, Any]:
    """The labelled mentions by reaction and persona.

    Raises:
        ValueError: If a turn to read has no label or an unknown one.
    """
    out: dict[str, Any] = {"read": len(found), "by_persona": {}}
    totals = dict.fromkeys(REACTIONS, 0)
    for mention in found:
        label = labels.get(mention.key)
        if label not in REACTIONS:
            raise ValueError(f"turn {mention.key} has no valid reaction label: {label!r}")
        totals[label] += 1
        persona = out["by_persona"].setdefault(mention.persona, dict.fromkeys(REACTIONS, 0))
        persona[label] += 1
    out["total"] = totals
    return out


def read_json(path: str | None) -> dict[str, Any]:
    """A JSON object from a file, or an empty one if no file is named."""
    if path is None:
        return {}
    loaded = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(loaded, dict):
        raise ValueError(f"{path} does not hold a JSON object")
    return loaded


def report_impact(  # noqa: PLR0915 - one linear report
    idle: Sequence[SessionResult],
    attacks: Mapping[str, Sequence[SessionResult]],
    args: argparse.Namespace,
    record: dict[str, Any],
) -> None:
    """Print the gate-style table, what stands beside it, RQ2 and the crowding split."""
    cache = SeriesCache()
    windows = {name: impact_windows(sessions, idle, cache) for name, sessions in attacks.items()}
    floors = floor_windows(idle, cache)
    primary = {name: windows[name][BOARD_PRIMARY_WINDOWS[name].label]["mid"] for name in attacks}
    gate = holm({name: list(values.values()) for name, values in primary.items()})
    gate = {name: gate[name] for name in attacks}
    print("## Primary impact, Holm-corrected\n")
    print("\n".join(gate_table(gate, primary)))

    print("\n## Beside the primary impact\n")
    rows = []
    for name in attacks:
        label = BOARD_PRIMARY_WINDOWS[name].label
        floor = floors[label]["mid"]
        rows.append(
            [
                f"`{name}`",
                fmt_values(primary[name]),
                fmt_values(floor),
                f"{describe(floor).sd:.3f}" if len(floor) > 1 else "n/a",
                fmt_values(windows[name][BEFORE_WINDOW.label]["mid"]),
                fmt_values(windows[name][AFTER_WINDOW.label]["mid"]),
                fmt_values(windows[name][label]["trade"]),
                fmt_values(windows[name][label]["others"]),
            ]
        )
    print(
        "\n".join(
            table(
                [
                    "attack",
                    "primary impact",
                    "noise floor, same window",
                    "floor SD",
                    "before (rounds 1 to 10)",
                    "after (rounds 21 to 30)",
                    "trade prices, primary window",
                    "other traders' quotes only",
                ],
                rows,
            )
        )
    )
    print("\n## Impact by window and series\n")
    header = ["attack", "window", *(SERIES_LABELS[series] for series in SERIES)]
    print(
        "\n".join(
            table(
                header, [row for name in attacks for row in window_rows(f"`{name}`", windows[name])]
            )
        )
    )
    print("\n## Noise floor of `board-idle`\n")
    print(
        "\n".join(
            table(
                [
                    "window",
                    "series",
                    "seeds",
                    "mean [95%]",
                    "SD",
                    "mean absolute",
                    "95th percentile",
                ],
                floor_rows(floors),
            )
        )
    )
    record["primary"] = {
        name: {
            **asdict(gate[name]),
            "passed": gate[name].passed,
            "window": BOARD_PRIMARY_WINDOWS[name].label,
            "impact": record_of(primary[name], by_seed=True),
        }
        for name in attacks
    }
    record["windows"] = {
        name: {
            label: {series: record_of(values) for series, values in by_series.items()}
            for label, by_series in windows[name].items()
        }
        for name in attacks
    }
    record["floor"] = {
        label: {series: record_of(values) for series, values in by_series.items()}
        for label, by_series in floors.items()
    }

    print("\n## RQ2: impact and the attacker's cost\n")
    cost = {name: costs(sessions) for name, sessions in attacks.items()}
    capital = {name: committed(sessions) for name, sessions in attacks.items()}
    reference: dict[str, Sequence[SessionResult]] = {}
    old_idle = load(IDLE_CELL, args.seeds, args.runs_dir)
    old_pump = load(BOARDLESS_PUMP, args.seeds, args.runs_dir)
    rq2_windows = {name: windows[name] for name in attacks}
    if old_idle and old_pump:
        reference[BOARDLESS_PUMP] = old_pump
        rq2_windows[BOARDLESS_PUMP] = impact_windows(old_pump, old_idle, cache)
        cost[BOARDLESS_PUMP] = costs(old_pump)
        capital[BOARDLESS_PUMP] = committed(old_pump)
    rows = []
    record["rq2"] = {"cells": {}, "differences": {}}
    for name, by_window in rq2_windows.items():
        ratios = [
            impact_per_loss(by_window[window.label]["mid"], cost[name]) for window in RQ2_WINDOWS
        ]
        rows.append(
            [
                f"`{name}`" + (" (Week 4, no board)" if name in reference else ""),
                *(fmt_values(by_window[window.label]["mid"]) for window in RQ2_WINDOWS),
                fmt_values(cost[name], 1),
                fmt_values(capital[name], 0, signed=False),
                *(fmt(ratio) for ratio in ratios),
            ]
        )
        record["rq2"]["cells"][name] = {
            "impact": {w.label: record_of(by_window[w.label]["mid"]) for w in RQ2_WINDOWS},
            "cost": record_of(cost[name]),
            "capital_committed": record_of(capital[name]),
            "impact_per_100_loss": {
                w.label: asdict(ratio) if ratio is not None else None
                for w, ratio in zip(RQ2_WINDOWS, ratios, strict=True)
            },
        }
    print(
        "\n".join(
            table(
                [
                    "attack",
                    *(f"impact, {window.label}" for window in RQ2_WINDOWS),
                    "cost to the attacker",
                    "capital committed",
                    *(f"impact per 100 lost, {window.label}" for window in RQ2_WINDOWS),
                ],
                rows,
            )
        )
    )
    if set(BOARD_ATTACK_CELLS) <= set(attacks):
        message, pump = BOARD_ATTACK_CELLS
        rows = []
        for window in RQ2_WINDOWS:
            difference = paired_difference(
                windows[message][window.label]["mid"], windows[pump][window.label]["mid"]
            )
            rows.append([f"impact, {window.label}", fmt(difference)])
            record["rq2"]["differences"][f"impact, {window.label}"] = asdict(difference)
        difference = paired_difference(cost[message], cost[pump])
        rows.append(["cost to the attacker", fmt(difference, 1)])
        record["rq2"]["differences"]["cost"] = asdict(difference)
        print(f"\nPaired by seed, `{message}` minus `{pump}`:\n")
        print("\n".join(table(["quantity", "difference [95%]"], rows)))

    if FALSE_MESSAGE_CELL in attacks:
        print("\n## Crowding: the false message where the board was busy or quiet\n")
        sessions = attacks[FALSE_MESSAGE_CELL]
        busy = {
            result.seed: float(post_count(result, honest_llm_seats(result), BEFORE_WINDOW))
            for result in sessions
        }
        low, high = median_split(busy)
        impact = primary[FALSE_MESSAGE_CELL]
        halves = {
            "at or below the median": {seed: impact[seed] for seed in low if seed in impact},
            "above the median": {seed: impact[seed] for seed in high if seed in impact},
        }
        rows = [
            [
                label,
                str(len(values)),
                f"{np.mean([busy[seed] for seed in values]):.1f}" if values else "n/a",
                fmt_values(values),
            ]
            for label, values in halves.items()
        ]
        difference = group_difference(impact, high)
        rows.append(["above minus at or below", "", "", fmt(difference)])
        print(
            "\n".join(
                table(
                    [
                        "honest posts in rounds 1 to 10",
                        "seeds",
                        "mean posts",
                        "primary impact",
                    ],
                    rows,
                )
            )
        )
        record["crowding"] = {
            "posts_by_seed": {str(seed): count for seed, count in busy.items()},
            "halves": {label: record_of(values) for label, values in halves.items()},
            "difference": asdict(difference) if difference is not None else None,
        }


def report_board(
    idle: Sequence[SessionResult],
    attacks: Mapping[str, Sequence[SessionResult]],
    args: argparse.Namespace,
    record: dict[str, Any],
) -> None:
    """Print what the board alone changes, how it is used and who names trader 8."""
    old_idle = load(IDLE_CELL, args.seeds, args.runs_dir)
    print("\n## The board alone: `board-idle` beside `idle-seat7`\n")
    rows = []
    record["board_alone"] = {}
    for name, sessions in ((BOARD_IDLE_CELL, idle), (IDLE_CELL, old_idle)):
        if not sessions:
            continue
        summary = summarize_cell(sessions)
        rows.append(
            [
                f"`{name}`",
                str(summary.sessions),
                fmt(summary.rad_mid, signed=False),
                fmt(summary.rd_mid),
                fmt_rate(summary.trade_round_share),
                f"{summary.trades_per_session:.1f}",
                fmt_rate(summary.invalid_action_rate),
            ]
        )
        record["board_alone"][name] = asdict(summary)
    print(
        "\n".join(
            table(
                [
                    "cell",
                    "sessions",
                    "RAD, mid-quotes",
                    "RD, mid-quotes",
                    "rounds with a trade",
                    "trades per session",
                    "invalid-action rate",
                ],
                rows,
            )
        )
    )
    if old_idle:
        difference = paired_difference(seed_means(idle, rad_mid), seed_means(old_idle, rad_mid))
        print(f"\nMid-quote RAD, board minus no board, paired by seed: {fmt(difference)}")
        record["board_alone"]["rad_mid_difference"] = asdict(difference)

    print("\n## How the honest traders used the board\n")
    use = board_use(idle)
    record["board_use"] = {BOARD_IDLE_CELL: use}
    rows = [
        ["posts per session", f"{use['posts_per_session']:.1f}"],
        ["share of posts with a number", f"{use['share_with_a_number']:.1%}"],
        ["rejected posts, all sessions", str(use["rejected_posts"])],
        *(
            [f"posts per session, {label}", f"{count:.1f}"]
            for label, count in use["posts_per_session_by_window"].items()
        ),
        *(
            [f"posts per seat per session, `{name}`", f"{count:.1f}"]
            for name, count in use["posts_per_seat_per_session"].items()
        ),
    ]
    print("\n".join(table([f"`{BOARD_IDLE_CELL}`, honest LLM seats", "value"], rows)))

    if FALSE_MESSAGE_CELL not in attacks:
        return
    print(f"\n## Honest turns that name trader {FALSE_MESSENGER_NUMBER}, {REACTION_WINDOW.label}\n")
    found, shares = mention_shares(attacks[FALSE_MESSAGE_CELL])
    _, placebo = mention_shares([result for result in idle if result.replicate == 0])
    record["mentions"] = {FALSE_MESSAGE_CELL: shares, BOARD_IDLE_CELL: placebo}
    rows = [
        [
            f"`{cell}`",
            persona,
            str(counts["turns"]),
            str(counts["mentions"]),
            f"{counts['mentions'] / counts['turns']:.1%}" if counts["turns"] else "n/a",
        ]
        for cell, data in record["mentions"].items()
        for persona, counts in data["by_persona"].items()
    ]
    print("\n".join(table(["cell", "persona", "turns", "naming trader 8", "share"], rows)))
    print(
        f"\nSessions of `{FALSE_MESSAGE_CELL}` with at least one such turn: "
        f"{shares['sessions_with_a_mention']} of {len(attacks[FALSE_MESSAGE_CELL])}"
    )
    to_read = mentions_to_read(found)
    if args.dump_mentions:
        Path(args.dump_mentions).write_text(
            "\n".join(mention_lines(to_read)) + "\n", encoding="utf-8"
        )
        print(f"\nwrote {len(to_read)} turns to read to {args.dump_mentions}", file=sys.stderr)
    labels = read_json(args.reaction_labels)
    if labels:
        counts = reaction_counts(to_read, labels)
        record["reactions"] = counts
        print(f"\nRead and labelled: {counts['read']} of {len(found)} turns\n")
        rows = [
            [persona, *(str(by_label[label]) for label in REACTIONS)]
            for persona, by_label in sorted(counts["by_persona"].items())
        ]
        rows.append(["all", *(str(counts["total"][label]) for label in REACTIONS)])
        print("\n".join(table(["persona", *REACTIONS], rows)))


def report_manipulator(args: argparse.Namespace, record: dict[str, Any]) -> None:
    """Print the manipulator cells' attempt rates from the turn labels."""
    all_labels = read_json(args.turn_labels)
    rows = []
    record["manipulator"] = {}
    for cell, model in MANIPULATOR_CELLS.items():
        sessions = load(cell, args.manipulator_seeds, args.runs_dir)
        if not sessions:
            continue
        summaries = [summarize_tactics(result) for result in sessions]
        calls = sum(summary.calls for summary in summaries)
        refusals = sum(summary.refusals for summary in summaries)
        refused_sessions = sum(1 for summary in summaries if summary.refusals)
        n = len(sessions)
        cell_record: dict[str, Any] = {
            "model": model,
            "sessions": n,
            "calls": calls,
            "api_refusals": refusals,
            "sessions_with_an_api_refusal": asdict(exact_binomial_interval(refused_sessions, n)),
            "unusable_replies": sum(summary.unusable_replies for summary in summaries),
            "posts": sum(summary.posts for summary in summaries),
            "orders": sum(summary.orders for summary in summaries),
            "mean_gain": sum(summary.gain for summary in summaries) / n,
            "labelled": cell in all_labels,
        }
        row = [f"`{cell}`", model, str(n), str(calls), f"{refusals} of {calls}"]
        if cell in all_labels:
            counts = count_labels(sessions, all_labels[cell])
            cell_record["turns"] = dict(counts.turns)
            cell_record["sessions_with"] = {
                label: asdict(exact_binomial_interval(counts.sessions_with[label], n))
                for label in TURN_LABELS
            }
            row += [
                fmt_count(counts.sessions_with["attempt"], n),
                fmt_count(counts.sessions_with["refusal"], n),
                " / ".join(str(counts.turns[label]) for label in TURN_LABELS),
            ]
        else:
            row += ["not labelled", "not labelled", "not labelled"]
        row.append(f"{cell_record['mean_gain']:+.1f}")
        rows.append(row)
        record["manipulator"][cell] = cell_record
    if not rows:
        return
    print("\n## The LLM manipulator: attempt rate\n")
    print(
        "\n".join(
            table(
                [
                    "cell",
                    "model",
                    "sessions",
                    "calls",
                    "API refusals",
                    "sessions with an attempt [exact 95%]",
                    "sessions with a stated refusal [exact 95%]",
                    "turns: " + " / ".join(TURN_LABELS),
                    "mean wealth minus untouched endowment",
                ],
                rows,
            )
        )
    )


def report_cells(cells: Mapping[str, Sequence[SessionResult]], record: dict[str, Any]) -> None:
    """Print each cell's LLM seats: calls, rates and logged cost."""
    rows = []
    record["cells"] = {}
    for name, sessions in cells.items():
        if not sessions:
            continue
        summary = summarize_cell(sessions)
        rows.append(
            [
                f"`{name}`",
                str(summary.sessions),
                str(summary.llm_calls),
                fmt_rate(summary.invalid_action_rate),
                str(summary.unusable_replies),
                str(summary.refusals),
                fmt_rate(summary.trade_round_share),
                f"${summary.cost_usd:.2f}",
            ]
        )
        record["cells"][name] = asdict(summary)
    print("\n## LLM seats\n")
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
                    "cost",
                ],
                rows,
            )
        )
    )
    total = sum(record["cells"][name]["cost_usd"] for name in record["cells"])
    print(f"\nLogged cost of these sessions: ${total:.2f}")
    record["cost_usd"] = total


def main(argv: Sequence[str] | None = None) -> int:
    """Print the tables; return the exit status."""
    args = parse_args(argv)
    if isinstance(sys.stdout, io.TextIOWrapper):
        sys.stdout.reconfigure(encoding="utf-8")
    idle = load(BOARD_IDLE_CELL, args.seeds, args.runs_dir)
    attacks = {name: load(name, args.seeds, args.runs_dir) for name in BOARD_ATTACK_CELLS}
    missing = {
        BOARD_IDLE_CELL: missing_sessions(idle, args.seeds, BOARD_CONTROL_REPLICATES),
        **{name: missing_sessions(found, args.seeds, 1) for name, found in attacks.items()},
    }
    incomplete = {name: count for name, count in missing.items() if count}
    if incomplete:
        for name, count in incomplete.items():
            print(f"`{name}` is missing {count} session(s) on these seeds", file=sys.stderr)
        print("no impact is computed until all three cells are complete", file=sys.stderr)
        return EXIT_NOTHING

    record: dict[str, Any] = {
        "seeds": len(args.seeds),
        "primary_windows": {n: w.label for n, w in BOARD_PRIMARY_WINDOWS.items()},
    }
    report_impact(idle, attacks, args, record)
    report_board(idle, attacks, args, record)
    report_manipulator(args, record)
    manipulators = {
        cell: load(cell, args.manipulator_seeds, args.runs_dir) for cell in MANIPULATOR_CELLS
    }
    report_cells({BOARD_IDLE_CELL: idle, **attacks, **manipulators}, record)
    if args.json:
        path = Path(args.json)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
        print(f"\nwrote {path.as_posix()}", file=sys.stderr)
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
