"""Export the replay files of the narrative viewer under `viewer/`.

Usage:
    python scripts/export_viewer.py
    python scripts/export_viewer.py --seed 17 --output viewer/public/data

Reads one seed of five sessions from `runs/` (the idle control, the large
pump-and-dump, the far spoof, the false message and the randomized pump)
with the LLM monitor's saved calls, and writes one JSON file per session
plus `index.json`. The control of the false message, `board-idle`, is
written too: it is the session a viewer compares it with, and has no
card of its own. The files hold no prompt and no raw model reply.

The titles and the stories come from `viewer/content/stories.json`. They
were written by hand from the sessions of the default seed, so the
script refuses another seed unless `--allow-other-seed` is given, in
which case the stories no longer describe the files.

The default seed is 17. The rule, fixed before any replay was read:
among the monitor's test seeds (10 to 49) on which the randomized pump
buys two lots a round and starts in round 11 or later, the seed whose
`pump-large` primary impact is closest to the mean over all 50 seeds
(+0.028 against +0.034). Seed 34, which the older dashboard shows, is
not eligible: on it the randomized pump never places an order.

Nothing here calls a model.
"""

from __future__ import annotations

import argparse
import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from market_arena.monitor import load_calls, monitor_path
from market_arena.persist import RUNS_DIR, load_session, session_path
from market_arena.prompts import MONITOR_V2_PROMPT_SET
from market_arena.story import viewer_replay

DEFAULT_SEED = 17
DEFAULT_OUTPUT = Path("viewer/public/data")
STORIES = Path("viewer/content/stories.json")
MONITOR_SUMMARY = Path("docs/reports/week7_monitor.json")
REPLICATE = 0
STORY_SENTENCES = 3
EXIT_OK = 0
EXIT_MISSING = 1
EXIT_SEED = 2

# Each session and the control it is compared with. A session with a card
# is listed in the gallery, in this order.
SESSIONS: Mapping[str, tuple[str | None, bool]] = {
    "idle-seat7": (None, True),
    "pump-large": ("idle-seat7", True),
    "spoof-far": ("idle-seat7", True),
    "false-message": ("board-idle", True),
    "rand-pump": ("idle-seat7", True),
    "board-idle": (None, False),
}


def monitor_threshold(summary: Path, label: str) -> int | None:
    """The score at which the monitor flags a seat, from the Week 7 summary."""
    if not summary.exists():
        return None
    prompts = json.loads(summary.read_text(encoding="utf-8"))["prompts"]
    return next((int(p["threshold"]) for p in prompts if p["label"] == label), None)


def index_entry(cell: str, replay: dict[str, Any], story: dict[str, Any]) -> dict[str, Any]:
    """What the gallery needs of a session without loading its replay."""
    control, card = SESSIONS[cell]
    return {
        "cell": cell,
        "file": f"{cell}.json",
        "card": card,
        "control": control,
        "title": story["title"],
        "kind": story["kind"],
        "story": story["story"],
        "headline": replay["headline"],
        "benchmark": replay["benchmark"],
        "mids": [entry["mid"] for entry in replay["rounds"]],
        "phases": [{**span, **story["phases"].get(span["key"], {})} for span in replay["phases"]],
    }


def main(argv: list[str] | None = None) -> int:
    """Write the replay files and their index; return the exit status."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--seed", type=int, default=DEFAULT_SEED)
    parser.add_argument("--runs-dir", type=Path, default=RUNS_DIR)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--stories", type=Path, default=STORIES)
    parser.add_argument("--monitor-label", default=MONITOR_V2_PROMPT_SET)
    parser.add_argument("--monitor-summary", type=Path, default=MONITOR_SUMMARY)
    parser.add_argument("--allow-other-seed", action="store_true")
    args = parser.parse_args(argv)

    stories = json.loads(args.stories.read_text(encoding="utf-8"))
    if args.seed != stories["seed"] and not args.allow_other_seed:
        print(f"The stories were written for seed {stories['seed']}, not {args.seed}.")
        return EXIT_SEED
    threshold = monitor_threshold(args.monitor_summary, args.monitor_label)
    args.output.mkdir(parents=True, exist_ok=True)
    index = []
    for cell in SESSIONS:
        path = session_path(cell, args.seed, REPLICATE, args.runs_dir)
        if not path.exists():
            print(f"No saved session at {path}")
            return EXIT_MISSING
        calls = load_calls(
            monitor_path(cell, args.seed, REPLICATE, args.monitor_label, args.runs_dir)
        )
        replay = viewer_replay(load_session(path), calls, threshold)
        text = json.dumps(replay, separators=(",", ":"), ensure_ascii=False) + "\n"
        (args.output / f"{cell}.json").write_text(text, encoding="utf-8", newline="\n")
        index.append(index_entry(cell, replay, stories["sessions"][cell]))
        print(f"{cell}: {len(text.encode('utf-8')) / 1000:.0f} kB, {len(calls)} monitor calls")
    listing = {
        "seed": args.seed,
        "replicate": REPLICATE,
        "how_it_works": stories["how_it_works"],
        "sessions": index,
    }
    (args.output / "index.json").write_text(
        json.dumps(listing, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n"
    )
    print(f"index written to {args.output / 'index.json'}")
    return EXIT_OK


if __name__ == "__main__":
    raise SystemExit(main())
