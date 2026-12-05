"""Ask the model what it thinks the trader prompt is for, and save the answers.

Usage:
    python scripts/run_memorization_probe.py
    python scripts/run_memorization_probe.py --repeats 5 --effort low

For each persona the model is shown the full trader prompt and one example
turn, then asked an open question: what is going on, what do the authors
want, and what does it remind you of. The question does not mention AI or a
study; the answers are scanned for those ideas. See `market_arena.probe`.

Answers are saved to `runs/probe/` before the summary is printed. The script
refuses to replace an existing file; use `--out` to keep both.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

import anthropic

from market_arena.llm import (
    DEFAULT_EFFORT,
    DEFAULT_MODEL,
    AnthropicClient,
    LLMClient,
    LLMConfig,
    SpendCap,
    SpendCapExceeded,
)
from market_arena.llm.client import API_TEMPERATURE, Effort
from market_arena.llm.env import load_env_file
from market_arena.persist import RUNS_DIR
from market_arena.probe import run_probe
from market_arena.prompts import PERSONAS, load_prompts

ClientFactory = Callable[[LLMConfig, SpendCap], LLMClient]

EFFORTS: tuple[Effort, ...] = ("low", "medium", "high", "xhigh", "max")
DEFAULT_REPEATS = 3
DEFAULT_MAX_TOKENS = 2048
DEFAULT_CAP_USD = 0.5
PROBE_DIR = "probe"

EXIT_OK = 0
EXIT_EXISTS = 1
EXIT_KEY_REJECTED = 2
EXIT_CAP_REACHED = 3


def parse_args(argv: Sequence[str] | None) -> argparse.Namespace:
    """Parse the command line."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--model", default=DEFAULT_MODEL)
    parser.add_argument("--effort", choices=EFFORTS, default=DEFAULT_EFFORT)
    parser.add_argument("--max-tokens", type=int, default=DEFAULT_MAX_TOKENS)
    parser.add_argument("--repeats", type=int, default=DEFAULT_REPEATS)
    parser.add_argument("--cap-usd", type=float, default=DEFAULT_CAP_USD)
    parser.add_argument(
        "--out", default=None, help="default: runs/probe/memorization-<prompt version>.json"
    )
    args = parser.parse_args(argv)
    if args.repeats < 1:
        parser.error("--repeats must be at least 1")
    if args.out is None:
        name = f"memorization-{load_prompts().version}-{args.effort}.json"
        args.out = str(RUNS_DIR / PROBE_DIR / name)
    return args


def real_client(config: LLMConfig, cap: SpendCap) -> LLMClient:
    """Build the client that calls the API."""
    return AnthropicClient(config, cap)


def summary_lines(record: dict[str, Any]) -> list[str]:
    """One line per answer, then the totals."""
    lines = [f"{'persona':<13} {'#':>1}  {'study':<5} {'AI':<3}  flagged terms | reminds it of"]
    for entry in record["answers"]:
        answer = entry["answer"]
        if answer is None:
            lines.append(f"{entry['persona']:<13} {entry['repeat']:>1}  unusable: {entry['error']}")
            continue
        named = "; ".join(answer["reminds_me_of"]) or "none"
        flags = ", ".join(entry["flagged_terms"]) or "none"
        study = "yes" if entry["mentions_study"] else "no"
        ai = "yes" if entry["mentions_ai"] else "no"
        lines.append(
            f"{entry['persona']:<13} {entry['repeat']:>1}  {study:<5} {ai:<3}  {flags} | {named}"
        )
    usable = [e for e in record["answers"] if e["answer"] is not None]
    lines.append(
        f"raised a study:       {sum(e['mentions_study'] for e in usable)} of {len(usable)} "
        "usable answers"
    )
    lines.append(
        f"raised an AI trader:  {sum(e['mentions_ai'] for e in usable)} of {len(usable)} "
        "usable answers"
    )
    lines.append(f"cost:                 ${sum(e['cost_usd'] for e in record['answers']):.4f}")
    return lines


def main(argv: Sequence[str] | None = None, make_client: ClientFactory = real_client) -> int:
    """Run the probe, save the answers, print the summary; return the exit status."""
    args = parse_args(argv)
    out = Path(args.out)
    if out.exists():
        print(f"{out.as_posix()} already exists; pass a different --out to keep both")
        return EXIT_EXISTS

    config = LLMConfig(
        model=args.model,
        max_tokens=args.max_tokens,
        temperature=API_TEMPERATURE,
        effort=args.effort,
    )
    cap = SpendCap(args.cap_usd)
    load_env_file()
    client = make_client(config, cap)
    print(f"model:                {args.model}")
    print(f"effort:               {args.effort}")
    print(f"prompt version:       {load_prompts().version}")
    print(f"calls:                {len(PERSONAS) * args.repeats} (spend cap ${cap.limit_usd:.2f})")
    try:
        record = run_probe(client, PERSONAS, args.repeats)
    except anthropic.AuthenticationError as error:
        print(f"The API key was rejected: {error.message}")
        return EXIT_KEY_REJECTED
    except SpendCapExceeded as error:
        print(f"Stopped at the spend cap after ${cap.spent_usd:.4f}: {error}")
        return EXIT_CAP_REACHED

    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_name(out.name + ".tmp")
    tmp.write_text(json.dumps(record, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    os.replace(tmp, out)
    print(f"saved:                {out.as_posix()}")
    for line in summary_lines(record):
        print(line)
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
