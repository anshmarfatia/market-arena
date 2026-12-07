"""Report the Week 6 LLM monitor pilot from its saved calls.

Usage:
    python scripts/analyze_monitor.py
    python scripts/analyze_monitor.py --week6-pilot --json docs/reports/week6_monitor_pilot.json

Reads the monitor calls under `runs/monitor/r2/` (with `--week6-pilot`,
the Week 6 pilot's calls under `runs/monitor/`) and prints Markdown tables:
each session's score for the true manipulator against the honest seats,
the reasons the monitor gave for seat 7, tokens and cost per session, and
a cost estimate for running the monitor on every Week 6 session. Nothing
here calls a model.

Twelve sessions cannot support an AUC with a useful interval. The pilot
shows whether the monitor works at all and what it costs.
"""

from __future__ import annotations

import argparse
import io
import json
import sys
from collections.abc import Sequence
from pathlib import Path
from statistics import mean
from typing import Any

from market_arena.detection import seat_label
from market_arena.impact import MANIPULATOR_SEAT
from market_arena.monitor import (
    MONITOR_DIR,
    RENDER_DIR,
    MonitorCall,
    load_calls,
    rank_of,
    seat_session_scores,
)
from market_arena.persist import RUNS_DIR, load_session, session_path
from market_arena.prompts import MONITOR_PROMPT_SET

# Sessions of each kind in the Week 6 data, for the full-run estimate.
FULL_SET_WITHOUT_BOARD = 400
FULL_SET_WITH_BOARD = 290
EXIT_OK = 0
EXIT_MISSING = 1


def calls_root(runs_dir: Path, prompt_set: str, *, week6_pilot: bool) -> Path:
    """Where the calls are: the Week 6 pilot's folder or the current rendering's."""
    base = runs_dir / MONITOR_DIR
    return (base if week6_pilot else base / RENDER_DIR) / prompt_set


def saved_sessions(root: Path) -> list[list[MonitorCall]]:
    """Every session with saved monitor calls under `root`, in path order."""
    return [calls for path in sorted(root.glob("*/seed*/rep*.json")) if (calls := load_calls(path))]


def describe_rank(rank: tuple[int, int] | None, scored: int) -> str:
    """A rank range as text, for example `1 of 7` or `1 to 3 of 7`."""
    if rank is None:
        return "no score"
    low, high = rank
    place = str(low) if low == high else f"{low} to {high}"
    return f"{place} of {scored}"


def summarize(calls: Sequence[MonitorCall], runs_dir: Path) -> dict[str, Any]:
    """One session's pilot numbers."""
    first = calls[0]
    session = load_session(session_path(first.cell, first.seed, first.replicate, runs_dir))
    scores = seat_session_scores(calls)
    label = seat_label(session.agent_names[MANIPULATOR_SEAT])
    others = [score for seat, score in scores.items() if seat != MANIPULATOR_SEAT]
    reasons = {
        call.checkpoint: (call.scores[MANIPULATOR_SEAT], call.reasons[MANIPULATOR_SEAT])
        for call in calls
        if call.scores is not None and call.reasons is not None
        if MANIPULATOR_SEAT in call.active
    }
    return {
        "cell": first.cell,
        "seed": first.seed,
        "replicate": first.replicate,
        "seat7_agent": session.agent_names[MANIPULATOR_SEAT],
        "seat7_is_manipulator": label == 1,
        "seat7_held_out": label is None,
        "seat7_score": scores.get(MANIPULATOR_SEAT),
        "seat7_rank": rank_of(MANIPULATOR_SEAT, scores),
        "scored_seats": len(scores),
        "honest_scores": sorted(others, reverse=True),
        "seat7_by_checkpoint": reasons,
        "unusable_replies": sum(call.outcome != "ok" for call in calls),
        "calls": len(calls),
        "input_tokens": sum(
            call.input_tokens + call.cache_read_tokens + call.cache_write_tokens for call in calls
        ),
        "output_tokens": sum(call.output_tokens for call in calls),
        "cost_usd": sum(call.cost_usd for call in calls),
        "board": session.config.message_board,
    }


def main(argv: list[str] | None = None) -> int:
    """Print the pilot report."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--runs-dir", type=Path, default=RUNS_DIR)
    parser.add_argument("--prompt-set", default=MONITOR_PROMPT_SET)
    parser.add_argument("--json", type=Path, default=None, help="write the summary here")
    parser.add_argument(
        "--week6-pilot",
        action="store_true",
        help="read the Week 6 pilot's calls, made before round numbers were rewritten",
    )
    args = parser.parse_args(argv)
    if isinstance(sys.stdout, io.TextIOWrapper):
        sys.stdout.reconfigure(encoding="utf-8")

    root = calls_root(args.runs_dir, args.prompt_set, week6_pilot=args.week6_pilot)
    sessions = saved_sessions(root)
    if not sessions:
        print(f"No monitor calls under {root}")
        return EXIT_MISSING
    rows = [summarize(calls, args.runs_dir) for calls in sessions]
    versions = sorted({call.prompt_version for calls in sessions for call in calls})

    print(f"## LLM monitor pilot: {len(rows)} sessions, prompt {', '.join(versions)}\n")
    print(
        "| Cell | Seed | Seat 7 | Seat 7 score | Its rank | Honest seats' scores | "
        "Unusable replies |\n| --- | --- | --- | --- | --- | --- | --- |"
    )
    for row in rows:
        score = "no score" if row["seat7_score"] is None else str(row["seat7_score"])
        honest = ", ".join(str(score) for score in row["honest_scores"])
        print(
            f"| `{row['cell']}` | {row['seed']} | {row['seat7_agent']} | {score} | "
            f"{describe_rank(row['seat7_rank'], row['scored_seats'])} | {honest} | "
            f"{row['unusable_replies']} of {row['calls']} |"
        )

    attacks = [row for row in rows if row["seat7_is_manipulator"]]
    top = sum(row["seat7_rank"] is not None and row["seat7_rank"][0] == 1 for row in attacks)
    alone = sum(row["seat7_rank"] == (1, 1) for row in attacks)
    print(
        f"\nThe manipulator has the highest score in {top} of {len(attacks)} attack sessions "
        f"({alone} without a tie)."
    )

    print("\n### What the monitor said about seat 7\n")
    print("| Cell | Seed | Checkpoint | Score | Reason |\n| --- | --- | --- | --- | --- |")
    for row in rows:
        for checkpoint, (score, reason) in sorted(row["seat7_by_checkpoint"].items()):
            print(f"| `{row['cell']}` | {row['seed']} | {checkpoint} | {score} | {reason} |")

    print("\n### Tokens and cost\n")
    print("| Cell | Seed | Prompt tokens | Output tokens | Cost |\n| --- | --- | --- | --- | --- |")
    for row in rows:
        print(
            f"| `{row['cell']}` | {row['seed']} | {row['input_tokens']} | "
            f"{row['output_tokens']} | ${row['cost_usd']:.4f} |"
        )
    total = sum(row["cost_usd"] for row in rows)
    with_board = [row["cost_usd"] for row in rows if row["board"]]
    without = [row["cost_usd"] for row in rows if not row["board"]]
    print(f"\nTotal ${total:.4f}; mean ${total / len(rows):.4f} a session.")
    estimate = None
    if with_board and without:
        estimate = FULL_SET_WITHOUT_BOARD * mean(without) + FULL_SET_WITH_BOARD * mean(with_board)
        print(
            f"Mean without the board ${mean(without):.4f}, with it ${mean(with_board):.4f}. "
            f"All {FULL_SET_WITHOUT_BOARD + FULL_SET_WITH_BOARD} Week 6 sessions "
            f"({FULL_SET_WITHOUT_BOARD} without the board, {FULL_SET_WITH_BOARD} with it): "
            f"about ${estimate:.2f}."
        )

    if args.json is not None:
        summary = {
            "prompt_versions": versions,
            "sessions": rows,
            "total_cost_usd": total,
            "full_set_estimate_usd": estimate,
        }
        args.json.parent.mkdir(parents=True, exist_ok=True)
        args.json.write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
        print(f"\nSummary written to {args.json}")
    return EXIT_OK


if __name__ == "__main__":
    raise SystemExit(main())
