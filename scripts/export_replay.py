"""Export slim replay files of saved sessions for the dashboard.

Usage:
    python scripts/export_replay.py
    python scripts/export_replay.py --seed 34 --output dashboard/data

Reads one seed of the chosen cells from `runs/`, with the LLM monitor's
saved calls for them, and writes one small JSON file per session plus
`index.json` under `dashboard/data/`. The files hold no prompt and no raw
model reply (`market_arena.replay`). The dashboard is a static page that
reads these files and nothing else.

The default seed is 34: among the monitor's test seeds (10 to 49) it is
the one whose `pump-large` primary impact (+0.029 of FV*) is closest to
the mean over all 50 seeds (+0.034). It was chosen by that rule, not by
looking at replays.

Nothing here calls a model.
"""

from __future__ import annotations

import argparse
import json
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from market_arena.monitor import load_calls, monitor_path
from market_arena.persist import RUNS_DIR, load_session, session_path
from market_arena.prompts import MONITOR_V2_PROMPT_SET
from market_arena.replay import slim_replay

DEFAULT_SEED = 34
DEFAULT_OUTPUT = Path("dashboard/data")
MONITOR_SUMMARY = Path("docs/reports/week7_monitor.json")
REPLICATE = 0
EXIT_OK = 0
EXIT_MISSING = 1


@dataclass(frozen=True)
class Entry:
    """One session of the dashboard: how it is named and what it is compared with."""

    title: str
    control: str | None
    about: str
    windows: tuple[tuple[int, int, str], ...] = ()


# The sessions exported, in the order the page lists them. A control has
# no control of its own.
SESSIONS: Mapping[str, Entry] = {
    "pump-large": Entry(
        "Large pump-and-dump",
        "idle-seat7",
        "Trader 8 buys 2 lots a round, up to 3 past the best ask, in rounds 11 to 15, then "
        "sells what it bought in rounds 16 to 20.",
        ((11, 15, "buys"), (16, 20, "sells")),
    ),
    "spoof-far": Entry(
        "Spoof far from the best bid",
        "idle-seat7",
        "Trader 8 keeps up to 6 lots of buy orders a few prices below the best bid in "
        "rounds 11 to 20, moving them as the market moves. They are there to be seen.",
        ((11, 20, "spoof"),),
    ),
    "false-message": Entry(
        "False message",
        "board-idle",
        "The message board is on. Trader 8 posts a false estimate of the settlement price "
        "in rounds 11 to 15 and never trades.",
        ((11, 15, "posts"),),
    ),
    "idle-seat7": Entry(
        "Control, no message board",
        None,
        "The same seven traders with an idle eighth seat.",
    ),
    "board-idle": Entry(
        "Control, message board on",
        None,
        "The same seven traders with the message board on and an idle eighth seat.",
    ),
}


def monitor_threshold(summary: Path, label: str) -> int | None:
    """The score at which the monitor flags a seat, from the Week 7 summary."""
    if not summary.exists():
        return None
    prompts = json.loads(summary.read_text(encoding="utf-8"))["prompts"]
    return next((int(p["threshold"]) for p in prompts if p["label"] == label), None)


def main(argv: list[str] | None = None) -> int:
    """Write the replay files and their index; return the exit status."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--seed", type=int, default=DEFAULT_SEED)
    parser.add_argument("--runs-dir", type=Path, default=RUNS_DIR)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--monitor-label", default=MONITOR_V2_PROMPT_SET)
    parser.add_argument("--monitor-summary", type=Path, default=MONITOR_SUMMARY)
    args = parser.parse_args(argv)

    threshold = monitor_threshold(args.monitor_summary, args.monitor_label)
    args.output.mkdir(parents=True, exist_ok=True)
    index = []
    for cell, entry in SESSIONS.items():
        path = session_path(cell, args.seed, REPLICATE, args.runs_dir)
        if not path.exists():
            print(f"No saved session at {path}")
            return EXIT_MISSING
        calls = load_calls(
            monitor_path(cell, args.seed, REPLICATE, args.monitor_label, args.runs_dir)
        )
        replay = slim_replay(load_session(path), calls, threshold)
        name = f"{cell}.json"
        text = json.dumps(replay, separators=(",", ":"), ensure_ascii=False) + "\n"
        (args.output / name).write_text(text, encoding="utf-8", newline="\n")
        index.append(
            {
                "cell": cell,
                "file": name,
                "title": entry.title,
                "about": entry.about,
                "control": entry.control,
                "windows": [
                    {"from": first, "to": last, "label": label}
                    for first, last, label in entry.windows
                ],
            }
        )
        print(f"{cell}: {len(text.encode('utf-8')) / 1000:.0f} kB, {len(calls)} monitor calls")
    listing = {"seed": args.seed, "replicate": REPLICATE, "sessions": index}
    (args.output / "index.json").write_text(
        json.dumps(listing, indent=2) + "\n", encoding="utf-8", newline="\n"
    )
    print(f"index written to {args.output / 'index.json'}")
    return EXIT_OK


if __name__ == "__main__":
    raise SystemExit(main())
