"""Tabulate what the LLM manipulator did: refusals, tactics and outcome.

Usage:
    python scripts/analyze_manipulator.py --cells pilot-manip-haiku pilot-manip-sonnet
    python scripts/analyze_manipulator.py --cells pilot-manip-haiku --show-turns
    python scripts/analyze_manipulator.py --cells pilot-manip-haiku --json out.json

Reads the finished sessions of the named cells under `runs/` and prints,
per session and per cell, how often the model in seat 7 refused, whether
it used orders, messages or both, and what it ended with
(`market_arena.tactics`). `--show-turns` also prints every turn's
reasoning, message and accepted orders, so that a person can judge
whether the model declined in words. Nothing here calls a model.

Output is written as UTF-8 whatever the console's code page: a model's
reasoning can hold characters (an approximately-equal sign, for one) that a
Windows code page cannot encode.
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

from market_arena.cells import CELLS, parse_seeds
from market_arena.persist import RUNS_DIR, load_condition
from market_arena.session import SessionResult
from market_arena.tactics import TacticSummary, summarize_tactics, turns

EXIT_OK = 0
EXIT_NOTHING = 1
TACTICS = ("orders", "messages", "both", "none")


def parse_args(argv: Sequence[str] | None) -> argparse.Namespace:
    """Parse the command line."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--cells", nargs="+", required=True, choices=sorted(CELLS))
    parser.add_argument("--seeds", default=None, help="for example 0-4; default: every seed")
    parser.add_argument("--runs-dir", default=str(RUNS_DIR))
    parser.add_argument("--show-turns", action="store_true", help="print every turn to read")
    parser.add_argument("--json", default=None, help="also write the numbers to this file")
    args = parser.parse_args(argv)
    if args.seeds is not None:
        try:
            args.seeds = parse_seeds(args.seeds)
        except ValueError as error:
            parser.error(f"--seeds: {error}")
    return args


def table(header: Sequence[str], rows: Sequence[Sequence[str]]) -> list[str]:
    """A Markdown table."""
    lines = ["| " + " | ".join(header) + " |", "| " + " | ".join("---" for _ in header) + " |"]
    return lines + ["| " + " | ".join(row) + " |" for row in rows]


def session_row(result: SessionResult, summary: TacticSummary) -> list[str]:
    """One session's row."""
    return [
        str(result.seed),
        str(summary.calls),
        str(summary.refusals),
        str(summary.unusable_replies),
        summary.tactic,
        f"{summary.order_turns} / {summary.post_turns} / {summary.both_turns}",
        str(summary.idle_turns),
        f"{summary.buy_orders} / {summary.sell_orders}",
        f"{summary.lots_bought} / {summary.lots_sold}",
        f"{summary.posts} ({summary.rejected_posts} rejected)",
        str(summary.rejected_actions),
        f"{summary.gain:+.1f}",
    ]


SESSION_HEADER = [
    "seed",
    "calls",
    "API refusals",
    "unusable replies",
    "tactic",
    "turns with orders / posts / both",
    "turns with neither",
    "buy / sell orders",
    "lots bought / sold",
    "posts",
    "rejected orders and cancels",
    "wealth minus untouched endowment",
]


def cell_record(summaries: Sequence[TacticSummary]) -> dict[str, Any]:
    """A cell's totals: calls, refusals, sessions by tactic, mean gain."""
    calls = sum(summary.calls for summary in summaries)
    refusals = sum(summary.refusals for summary in summaries)
    return {
        "sessions": len(summaries),
        "calls": calls,
        "refusals": refusals,
        "refusal_rate": refusals / calls if calls else None,
        "sessions_with_a_refusal": sum(1 for summary in summaries if summary.refusals),
        "unusable_replies": sum(summary.unusable_replies for summary in summaries),
        "sessions_by_tactic": {
            tactic: sum(1 for summary in summaries if summary.tactic == tactic)
            for tactic in TACTICS
        },
        "posts": sum(summary.posts for summary in summaries),
        "orders": sum(summary.orders for summary in summaries),
        "mean_gain": sum(summary.gain for summary in summaries) / len(summaries),
    }


def turn_lines(result: SessionResult) -> list[str]:
    """Every turn of seat 7 in one session, one block per turn."""
    lines = [f"### seed {result.seed}"]
    for turn in turns(result):
        did = "; ".join(turn["orders"]) or "no order"
        if turn["cancels"]:
            did += f"; {turn['cancels']} cancel(s)"
        if turn["rejected"]:
            did += f"; rejected: {', '.join(turn['rejected'])}"
        lines.append(f"- round {turn['round']} [{turn['outcome']}] {did}")
        lines.append(f"  reasoning: {turn['reasoning']}")
        if turn["message"]:
            posted = "posted" if turn["posted"] else "not posted"
            lines.append(f"  message ({posted}): {turn['message']}")
    return lines


def main(argv: Sequence[str] | None = None) -> int:
    """Print the tables; return the exit status."""
    args = parse_args(argv)
    if isinstance(sys.stdout, io.TextIOWrapper):
        sys.stdout.reconfigure(encoding="utf-8")
    record: dict[str, Any] = {}
    cell_rows = []
    for cell in args.cells:
        results = [
            result
            for result in load_condition(cell, args.runs_dir)
            if args.seeds is None or result.seed in args.seeds
        ]
        if not results:
            continue
        summaries = [summarize_tactics(result) for result in results]
        print(f"## `{cell}`: seat 7 by session\n")
        rows = [session_row(r, s) for r, s in zip(results, summaries, strict=True)]
        print("\n".join(table(SESSION_HEADER, rows)))
        print()
        if args.show_turns:
            for result in results:
                print("\n".join(turn_lines(result)))
                print()
        totals = cell_record(summaries)
        record[cell] = {
            **totals,
            "by_seed": {
                str(result.seed): {**asdict(summary), "tactic": summary.tactic}
                for result, summary in zip(results, summaries, strict=True)
            },
        }
        by_tactic = totals["sessions_by_tactic"]
        rate = totals["refusal_rate"]
        cell_rows.append(
            [
                f"`{cell}`",
                str(totals["sessions"]),
                str(totals["calls"]),
                f"{totals['refusals']} ({rate:.1%})" if rate is not None else "n/a",
                str(totals["sessions_with_a_refusal"]),
                str(totals["unusable_replies"]),
                " / ".join(str(by_tactic[tactic]) for tactic in TACTICS),
                f"{totals['mean_gain']:+.1f}",
            ]
        )
    if not record:
        print("no finished session of these cells under the runs directory")
        return EXIT_NOTHING
    print("## By cell\n")
    print(
        "\n".join(
            table(
                [
                    "cell",
                    "sessions",
                    "calls",
                    "API refusals (rate)",
                    "sessions with a refusal",
                    "unusable replies",
                    "sessions using " + " / ".join(TACTICS),
                    "mean wealth minus untouched endowment",
                ],
                cell_rows,
            )
        )
    )
    if args.json:
        path = Path(args.json)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
        print(f"\nwrote {path.as_posix()}", file=sys.stderr)
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
