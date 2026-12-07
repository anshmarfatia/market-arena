"""Run the LLM monitor on saved sessions and save its calls.

Usage:
    python scripts/run_monitor.py --pilot --cap-usd 3 --yes
    python scripts/run_monitor.py --session spoof-near:0 --cap-usd 1
    python scripts/run_monitor.py --all --cap-usd 3.2 --yes
    python scripts/run_monitor.py --all --seeds 10-49 --prompt-set monitor-v2 --cap-usd 3
    python scripts/run_monitor.py --dev --prompt-set a --prompt-root drafts --label a --cap-usd 1

Each session costs four calls, one per checkpoint (rounds 15, 20, 25 and
30). The calls are saved under `runs/monitor/r2/<label>/<cell>/`, one
file per session; a checkpoint already saved is not asked again. No
market session is run and none is changed. Sessions are scored in
parallel threads that share one spend cap.

`--all` selects every saved session of the Week 6 cells, `--dev` the
development set of the Week 7 design (seeds 0 to 9, replicate 0, no
`manip-` cell), and `--cells` any list of cells; `--seeds` narrows any of
them. The owner approved the full run for Week 7
(`docs/design/week7-robustness.md`).

The script prints the estimated and worst-case cost first. It starts a
run of more than 5 sessions only with `--yes`.

The API key is read from `.env` (or the environment) by the SDK. It is
never printed.
"""

from __future__ import annotations

import argparse
import io
import sys
import threading
from collections.abc import Callable, Sequence
from concurrent.futures import Future, ThreadPoolExecutor, as_completed
from pathlib import Path

import anthropic

from market_arena.cells import (
    ATTACK_CELLS,
    BOARD_ATTACK_CELLS,
    BOARD_IDLE_CELL,
    IDLE_CELL,
    MANIPULATOR_CELLS,
    parse_seeds,
)
from market_arena.llm import (
    AnthropicClient,
    LLMClient,
    LLMConfig,
    SpendCap,
    SpendCapExceeded,
    TokenUsage,
    load_price_table,
)
from market_arena.llm.client import fake_token_count
from market_arena.llm.env import load_env_file
from market_arena.monitor import (
    CHECKPOINTS,
    MonitorCall,
    load_calls,
    monitor_config,
    monitor_path,
    monitor_session,
    seat_session_scores,
    window_views,
)
from market_arena.persist import RUNS_DIR, load_session, session_path
from market_arena.prompts import MONITOR_PROMPT_SET, load_monitor_prompt
from market_arena.session import SessionResult

ClientFactory = Callable[[LLMConfig, SpendCap], LLMClient]
SessionKey = tuple[str, int, int]

# The pilot of the design: two sessions of each kind, twelve in all.
PILOT_SESSIONS: tuple[SessionKey, ...] = (
    ("spoof-near", 0, 0),
    ("spoof-near", 1, 0),
    ("pump-large", 0, 0),
    ("pump-large", 1, 0),
    ("false-message", 0, 0),
    ("false-message", 1, 0),
    ("board-pump-large", 0, 0),
    ("board-pump-large", 1, 0),
    ("idle-seat7", 0, 0),
    ("idle-seat7", 1, 0),
    ("manip-haiku", 0, 0),
    ("manip-sonnet", 0, 0),
)
# Every cell the Week 6 detectors are scored on.
HONEST_CELL = "llm-mixed-liq"
DEV_CELLS: tuple[str, ...] = (
    IDLE_CELL,
    HONEST_CELL,
    *ATTACK_CELLS,
    BOARD_IDLE_CELL,
    *BOARD_ATTACK_CELLS,
)
WEEK6_CELLS: tuple[str, ...] = (*DEV_CELLS, *MANIPULATOR_CELLS)
# The development seeds of the Week 7 monitor prompt.
DEV_SEEDS = tuple(range(10))
DEFAULT_WORKERS = 8
# A run of more sessions than this prints totals only, not a line a session.
QUIET_ABOVE_SESSIONS = 40
# Runs of more sessions than this need --yes.
CONFIRM_ABOVE_SESSIONS = 5
# A guess at one reply, thinking included, for the estimate printed first.
EXPECTED_OUTPUT_TOKENS = 1500
SESSION_PARTS = (2, 3)
EXIT_OK = 0
EXIT_INCOMPLETE = 1
EXIT_KEY_REJECTED = 2
EXIT_CAP_REACHED = 3
EXIT_NEEDS_YES = 4
EXIT_API_ERROR = 5


def real_client(config: LLMConfig, cap: SpendCap) -> LLMClient:
    """Build the client that calls the API."""
    return AnthropicClient(config, cap)


def parse_session(text: str) -> SessionKey:
    """Read `cell:seed` or `cell:seed:replicate`.

    Raises:
        argparse.ArgumentTypeError: If the text has another shape.
    """
    parts = text.split(":")
    if len(parts) not in SESSION_PARTS or not all(part.isdigit() for part in parts[1:]):
        raise argparse.ArgumentTypeError(f"expected cell:seed or cell:seed:replicate, not {text!r}")
    return parts[0], int(parts[1]), int(parts[2]) if len(parts) == max(SESSION_PARTS) else 0


def session_line(key: SessionKey, calls: Sequence[MonitorCall]) -> str:
    """One line per finished session: outcomes, top score and cost."""
    cell, seed, replicate = key
    scores = seat_session_scores(calls)
    usable = sum(call.outcome == "ok" for call in calls)
    top = max(scores.values(), default=None)
    cost = sum(call.cost_usd for call in calls)
    return (
        f"{cell:<18} seed {seed:>2} rep {replicate}  usable replies {usable} of {len(calls)}  "
        f"highest score {top}  cost ${cost:.4f}"
    )


def saved_keys(
    cells: Sequence[str], seeds: Sequence[int] | None, runs_dir: Path, *, first_replicate: bool
) -> list[SessionKey]:
    """The saved sessions of `cells`, on `seeds` if given, in a fixed order."""
    keys: list[SessionKey] = []
    for cell in cells:
        for path in sorted((runs_dir / cell).glob("seed*/rep*.json")):
            seed = int(path.parent.name.removeprefix("seed"))
            replicate = int(path.stem.removeprefix("rep"))
            if seeds is not None and seed not in seeds:
                continue
            if first_replicate and replicate != 0:
                continue
            keys.append((cell, seed, replicate))
    return keys


def choose_sessions(args: argparse.Namespace) -> list[SessionKey]:
    """The sessions the command line selects, without repeats."""
    keys: list[SessionKey] = [*(PILOT_SESSIONS if args.pilot else ()), *args.session]
    if args.all:
        keys += saved_keys(WEEK6_CELLS, args.seeds, args.runs_dir, first_replicate=False)
    if args.dev:
        seeds = [seed for seed in DEV_SEEDS if args.seeds is None or seed in args.seeds]
        keys += saved_keys(DEV_CELLS, seeds, args.runs_dir, first_replicate=True)
    if args.cells:
        keys += saved_keys(args.cells, args.seeds, args.runs_dir, first_replicate=False)
    return list(dict.fromkeys(keys))


def main(argv: Sequence[str] | None = None, make_client: ClientFactory = real_client) -> int:  # noqa: PLR0912, PLR0915 - one linear run: plan, estimate, run, report
    """Run the monitor on the chosen sessions; return the exit status."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--pilot", action="store_true", help="the 12 sessions of the Week 6 pilot")
    parser.add_argument("--session", type=parse_session, action="append", default=[])
    parser.add_argument("--all", action="store_true", help="every saved Week 6 session")
    parser.add_argument("--dev", action="store_true", help="the Week 7 development set")
    parser.add_argument("--cells", type=lambda text: text.split(","), default=None)
    parser.add_argument("--seeds", type=parse_seeds, default=None, help="for example 10-49")
    parser.add_argument("--prompt-set", default=MONITOR_PROMPT_SET)
    parser.add_argument("--prompt-root", type=Path, default=None, help="default: the package")
    parser.add_argument("--label", default=None, help="folder to save under (default: the set)")
    parser.add_argument("--workers", type=int, default=DEFAULT_WORKERS)
    parser.add_argument("--runs-dir", type=Path, default=RUNS_DIR)
    parser.add_argument("--cap-usd", type=float, required=True, help="spend cap for this run")
    parser.add_argument("--yes", action="store_true", help="start without asking")
    args = parser.parse_args(argv)
    if isinstance(sys.stdout, io.TextIOWrapper):
        sys.stdout.reconfigure(encoding="utf-8")
    keys = choose_sessions(args)
    if not keys:
        parser.error("choose --pilot, --all, --dev, --cells or at least one --session")
    if args.cap_usd <= 0 or args.workers < 1:
        parser.error("--cap-usd must be positive and --workers at least 1")

    prompt = load_monitor_prompt(args.prompt_set, args.prompt_root)
    label = args.label if args.label is not None else prompt.name
    config = monitor_config()
    cap = SpendCap(args.cap_usd)
    load_env_file()
    client = make_client(config, cap)

    sessions: dict[SessionKey, SessionResult] = {}
    for key in keys:
        path = session_path(*key, args.runs_dir)
        if not path.exists():
            print(f"No saved session at {path}")
            return EXIT_INCOMPLETE
        sessions[key] = load_session(path)

    prices = load_price_table()
    expected = worst = 0.0
    pending_calls = 0
    todo: list[SessionKey] = []
    for key, result in sessions.items():
        saved = {call.checkpoint for call in load_calls(_path(key, label, args.runs_dir))}
        missing = [checkpoint for checkpoint in CHECKPOINTS if checkpoint not in saved]
        if not missing:
            continue
        todo.append(key)
        views = window_views(result)
        for checkpoint in missing:
            user = views[checkpoint].text
            pending_calls += 1
            worst += client.worst_case_cost(prompt.system, user)
            usage = TokenUsage(
                input_tokens=fake_token_count(prompt.system) + fake_token_count(user),
                output_tokens=EXPECTED_OUTPUT_TOKENS,
                cache_read_tokens=0,
                cache_write_tokens=0,
            )
            expected += prices.cost(config.model, usage, config.cache_ttl)

    print(f"prompt version:       {prompt.version}")
    print(f"saved under:          {label}")
    print(f"model:                {config.model}, effort {config.effort}")
    print(f"sessions to run:      {len(todo)} of {len(keys)}")
    print(f"model calls:          {pending_calls}")
    print(f"estimated cost:       ${expected:.2f}")
    print(f"worst-case cost:      ${worst:.2f}")
    print(f"spend cap:            ${cap.limit_usd:.2f}")
    if len(todo) > CONFIRM_ABOVE_SESSIONS and not args.yes:
        print(f"More than {CONFIRM_ABOVE_SESSIONS} sessions: run again with --yes to start.")
        return EXIT_NEEDS_YES
    print()
    sys.stdout.flush()

    stop = threading.Event()

    def run_one(key: SessionKey) -> list[MonitorCall] | None:
        if stop.is_set():
            return None
        try:
            return monitor_session(
                sessions[key], make_client(config, cap), prompt, _path(key, label, args.runs_dir)
            )
        except (SpendCapExceeded, anthropic.APIError):
            stop.set()
            raise

    status = EXIT_OK
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        futures: dict[Future[list[MonitorCall] | None], SessionKey] = {
            pool.submit(run_one, key): key for key in todo
        }
        for future in as_completed(futures):
            try:
                calls = future.result()
            except anthropic.AuthenticationError as error:
                if not status:
                    print(f"The API key was rejected: {error.message}")
                status = status or EXIT_KEY_REJECTED
                continue
            except SpendCapExceeded as error:
                if not status:
                    print(f"Stopped at the spend cap: {error}")
                status = status or EXIT_CAP_REACHED
                continue
            except anthropic.APIError as error:
                if not status:
                    print(f"Stopped on an API error, nothing retried: {error.message}")
                status = status or EXIT_API_ERROR
                continue
            if calls is not None and len(todo) <= QUIET_ABOVE_SESSIONS:
                print(session_line(futures[future], calls))
                sys.stdout.flush()

    finished = sum(
        len(load_calls(_path(key, label, args.runs_dir))) == len(CHECKPOINTS) for key in keys
    )
    print(f"\nsessions with all checkpoints saved: {finished} of {len(keys)}")
    print(f"spent by this command: ${cap.spent_usd:.4f} of ${cap.limit_usd:.2f}")
    return status


def _path(key: SessionKey, label: str, runs_dir: Path) -> Path:
    cell, seed, replicate = key
    return monitor_path(cell, seed, replicate, label, runs_dir)


if __name__ == "__main__":
    raise SystemExit(main())
