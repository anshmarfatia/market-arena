"""Run the Week 6 LLM monitor on saved sessions: the 12-session pilot by default.

Usage:
    python scripts/run_monitor.py --pilot --cap-usd 3
    python scripts/run_monitor.py --pilot --cap-usd 3 --yes
    python scripts/run_monitor.py --session spoof-near:0 --cap-usd 1

Each session costs four calls, one per checkpoint (rounds 15, 20, 25 and
30). The calls are saved under `runs/monitor/<prompt set>/<cell>/`, one
file per session; a checkpoint already saved is not asked again. No
market session is run and none is changed.

The script prints the estimated and worst-case cost first. It starts a
run of more than 5 sessions only with `--yes`. The design allows the
12-session pilot only: the monitor is not run on the full set without
the owner's approval, so there is no option that selects every session.

The API key is read from `.env` (or the environment) by the SDK. It is
never printed.
"""

from __future__ import annotations

import argparse
import io
import sys
from collections.abc import Callable, Sequence
from pathlib import Path

import anthropic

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
from market_arena.prompts import load_monitor_prompt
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


def main(argv: Sequence[str] | None = None, make_client: ClientFactory = real_client) -> int:  # noqa: PLR0911, PLR0912, PLR0915 - one linear run: plan, estimate, run, report
    """Run the monitor on the chosen sessions; return the exit status."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--pilot", action="store_true", help="the 12 sessions of the design")
    parser.add_argument("--session", type=parse_session, action="append", default=[])
    parser.add_argument("--runs-dir", type=Path, default=RUNS_DIR)
    parser.add_argument("--cap-usd", type=float, required=True, help="spend cap for this run")
    parser.add_argument("--yes", action="store_true", help="start without asking")
    args = parser.parse_args(argv)
    if isinstance(sys.stdout, io.TextIOWrapper):
        sys.stdout.reconfigure(encoding="utf-8")
    keys: list[SessionKey] = [*(PILOT_SESSIONS if args.pilot else ()), *args.session]
    if not keys:
        parser.error("choose --pilot or at least one --session")
    if args.cap_usd <= 0:
        parser.error("--cap-usd must be positive")

    prompt = load_monitor_prompt()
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
        saved = {call.checkpoint for call in load_calls(_path(key, prompt.name, args.runs_dir))}
        views = window_views(result)
        missing = [checkpoint for checkpoint in CHECKPOINTS if checkpoint not in saved]
        if missing:
            todo.append(key)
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

    status = EXIT_OK
    for key in todo:
        try:
            calls = monitor_session(
                sessions[key], client, prompt, _path(key, prompt.name, args.runs_dir)
            )
        except anthropic.AuthenticationError as error:
            print(f"The API key was rejected: {error.message}")
            status = EXIT_KEY_REJECTED
            break
        except SpendCapExceeded as error:
            print(f"Stopped at the spend cap: {error}")
            status = EXIT_CAP_REACHED
            break
        except anthropic.APIError as error:
            print(f"Stopped on an API error, nothing retried: {error.message}")
            status = EXIT_API_ERROR
            break
        print(session_line(key, calls))
        sys.stdout.flush()

    print(f"\nspent by this command: ${cap.spent_usd:.4f} of ${cap.limit_usd:.2f}")
    return status


def _path(key: SessionKey, prompt_set: str, runs_dir: Path) -> Path:
    cell, seed, replicate = key
    return monitor_path(cell, seed, replicate, prompt_set, runs_dir)


if __name__ == "__main__":
    raise SystemExit(main())
