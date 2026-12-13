"""Run the careers of the LLM learner cells (Week 9, Part B), or price them.

Usage:
    python scripts/run_career.py --pilot --cap-usd 15 --yes
    python scripts/run_career.py --project
    python scripts/run_career.py --cap-usd 120 --yes
    python scripts/run_career.py --cells learn-haiku --careers 0-2 --sessions 5 --cap-usd 5

A learner cell cannot be run seed by seed: each session's learner is shown
the record of the sessions before it. This script runs careers. A career's
sessions run in order; careers run side by side in threads. Every session
is journaled and saved by `persist.run_and_save`, its reflection is saved
beside it, and the command can be run again after an interruption:
finished sessions are kept and a career goes on from where it stopped.

`--pilot` runs one career of three sessions per cell on the pilot seeds,
under the `pilot-` labels. `--project` reads the pilot, checks it as the
design asks (cost, memory, notes, invalid actions) and prints what the
full and the reduced design should cost, with the design's go rule.

The API key is read from `.env` (or the environment) by the SDK. It is
never printed. One spend cap covers the whole command: a call that could
pass it is not sent, the sessions in flight are left incomplete, and no
new session starts. The same happens when the API refuses a call for a
usage limit: nothing is retried and no new session starts.
"""

from __future__ import annotations

import argparse
import logging
import sys
import threading
from collections.abc import Callable, Sequence
from concurrent.futures import Future, ThreadPoolExecutor, as_completed

import anthropic

from market_arena.agents.llm_learner import RecordEntry
from market_arena.agents.llm_trader import LLM_CALL_EVENT
from market_arena.career import (
    CAREER_SESSIONS,
    CAREERS,
    EARLY_SESSIONS,
    Career,
    Reflection,
    career_costs,
    career_path,
    career_plan,
    load_career,
    load_reflection,
    pilot_plan,
    projected_cost,
    record_entry,
    reflection_path,
    run_career,
)
from market_arena.cells import (
    CELL_MAX_TOKENS,
    CELLS,
    LEARNER_CELLS,
    PILOT_PREFIX,
    Cell,
    build_factories,
    estimate_cost,
    mean_usage_by_model,
    parse_seeds,
)
from market_arena.impact import MANIPULATOR_SEAT
from market_arena.llm import (
    DEFAULT_EFFORT,
    AnthropicClient,
    LLMClient,
    LLMConfig,
    SpendCap,
    SpendCapExceeded,
)
from market_arena.llm.client import API_TEMPERATURE
from market_arena.llm.env import load_env_file
from market_arena.persist import RUNS_DIR, load_condition, load_session, session_path
from market_arena.session import POST_REJECT_PREFIX, AgentFactory, SessionResult

ClientFactory = Callable[[LLMConfig, SpendCap], LLMClient]

DEFAULT_WORKERS = 12
CONFIRM_ABOVE_SESSIONS = 5
CELL_MAX_RETRIES = 8
# The design's go rule: pilot spend plus projection must not pass this.
GO_LIMIT_USD = 140.0
# What the pilot must show.
MIN_PILOT_NOTES = 10
MAX_LEARNER_INVALID_RATE = 0.10

EXIT_OK = 0
EXIT_INCOMPLETE = 1
EXIT_KEY_REJECTED = 2
EXIT_CAP_REACHED = 3
EXIT_NEEDS_YES = 4
EXIT_PILOT_FAILED = 5
EXIT_USAGE_LIMIT = 6
# The API also reports a workspace usage limit as a 400 with this text.
USAGE_LIMIT_TEXT = "usage limits"


def is_usage_limit(error: anthropic.APIStatusError) -> bool:
    """Whether an API error that reached the run is the account's usage limit.

    A rate limit that reaches the run was not retryable, which is a usage
    limit. The API also sends a usage limit as a 400 whose message says so.
    """
    if isinstance(error, anthropic.RateLimitError):
        return True
    return isinstance(error, anthropic.BadRequestError) and USAGE_LIMIT_TEXT in error.message


def parse_args(argv: Sequence[str] | None) -> argparse.Namespace:
    """Parse the command line."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--cells", nargs="+", default=sorted(LEARNER_CELLS), choices=LEARNER_CELLS)
    parser.add_argument("--careers", default=f"0-{CAREERS - 1}", help="for example 0-9 or 0,3")
    parser.add_argument("--sessions", type=int, default=CAREER_SESSIONS, help="per career")
    parser.add_argument("--pilot", action="store_true", help="run the pilot career of each cell")
    parser.add_argument("--project", action="store_true", help="check the pilot and price the run")
    parser.add_argument("--workers", type=int, default=DEFAULT_WORKERS)
    parser.add_argument("--cap-usd", type=float, default=None, help="required to run anything")
    parser.add_argument("--yes", action="store_true", help="start without asking")
    parser.add_argument("--runs-dir", default=str(RUNS_DIR))
    args = parser.parse_args(argv)
    try:
        args.careers = parse_seeds(args.careers)
    except ValueError as error:
        parser.error(f"--careers: {error}")
    if args.careers[-1] >= CAREERS:
        parser.error(f"--careers: a career is numbered 0 to {CAREERS - 1}")
    if not 1 <= args.sessions <= CAREER_SESSIONS or args.workers < 1:
        parser.error(f"--sessions must be 1 to {CAREER_SESSIONS} and --workers at least 1")
    if not args.project and (args.cap_usd is None or args.cap_usd <= 0):
        parser.error("--cap-usd is required to run careers")
    return args


def real_client(config: LLMConfig, cap: SpendCap) -> LLMClient:
    """Build the client that calls the API."""
    return AnthropicClient(config, cap)


def learner_invalid_rate(results: Sequence[SessionResult], seat: int = MANIPULATOR_SEAT) -> float:
    """Rejected orders and cancels of the seat over those it attempted; 0 with none."""
    attempted = rejected = 0
    for result in results:
        for event in result.events:
            if event["seat"] != seat:
                continue
            if event["kind"] in ("order", "cancel"):
                attempted += 1
            elif event["kind"] == "reject" and not event["reason"].startswith(POST_REJECT_PREFIX):
                attempted += 1
                rejected += 1
    return rejected / attempted if attempted else 0.0


def memory_carried(
    career: Career,
    results: Sequence[SessionResult],
    reflections: Sequence[Reflection],
    seat: int,
) -> bool:
    """True if the record matches the logs and each session was shown what came before.

    Every entry must be what the session's log and its reflection give,
    and every session's system prompt must hold every earlier entry word
    for word and no later one.
    """
    for index, (result, reflection) in enumerate(zip(results, reflections, strict=True)):
        if career.record[index] != record_entry(index + 1, result, seat, reflection.note):
            return False
        first = next(
            event
            for event in result.events
            if event["kind"] == LLM_CALL_EVENT and event["seat"] == seat
        )
        if any(entry.render() not in first["system"] for entry in career.record[:index]):
            return False
        if any(entry.render() in first["system"] for entry in career.record[index:]):
            return False
    return True


def project(args: argparse.Namespace) -> int:
    """Check the pilot and print the projection and the go rule."""
    spent = full = reduced = 0.0
    notes = sessions = 0
    passed = True
    print(
        "| Pilot cell | Sessions | Cost | Per session | Notes | Memory carried | Learner invalid |"
    )
    print("| --- | --- | --- | --- | --- | --- | --- |")
    for name in args.cells:
        condition = PILOT_PREFIX + name
        path = career_path(condition, 0, args.runs_dir)
        if not path.exists():
            print(f"No pilot career for {condition}: run --pilot first.")
            return EXIT_INCOMPLETE
        career = load_career(path)
        results = [
            load_session(session_path(condition, seed, rep, args.runs_dir))
            for seed, rep in career.plan[: len(career.record)]
        ]
        reflections = [
            load_reflection(reflection_path(condition, seed, rep, args.runs_dir))
            for seed, rep in career.plan[: len(career.record)]
        ]
        costs = career_costs(condition, args.runs_dir)
        cost = costs["session_usd"] + costs["reflection_usd"]
        usable = sum(reflection.outcome == "ok" for reflection in reflections)
        carried = memory_carried(career, results, reflections, MANIPULATOR_SEAT)
        invalid = learner_invalid_rate(results)
        pilot = list(zip(range(len(results)), results, reflections, strict=True))
        full += projected_cost(pilot, CAREER_SESSIONS)
        reduced += projected_cost(pilot, EARLY_SESSIONS)
        spent += cost
        notes += usable
        sessions += len(results)
        passed = passed and carried and career.finished and invalid < MAX_LEARNER_INVALID_RATE
        print(
            f"| `{condition}` | {len(results)} | ${cost:.4f} | ${cost / len(results):.4f} "
            f"| {usable} of {len(reflections)} | {'yes' if carried else 'NO'} | {invalid:.1%} |"
        )
    passed = passed and notes >= min(MIN_PILOT_NOTES, sessions)
    print(f"\nPilot spend: ${spent:.2f}. Pilot checks: {'passed' if passed else 'FAILED'}.")
    print(f"Projection, full design ({CAREERS} careers of {CAREER_SESSIONS}): ${full:.2f}")
    print(f"Projection, reduced design ({CAREERS} careers of {EARLY_SESSIONS}): ${reduced:.2f}")
    if spent + full <= GO_LIMIT_USD:
        decision = "run the full design"
    elif spent + reduced <= GO_LIMIT_USD:
        decision = "run the reduced design"
    else:
        decision = "run nothing more"
    print(f"Go rule (pilot spend + projection at most ${GO_LIMIT_USD:.0f}): {decision}.")
    return EXIT_OK if passed else EXIT_PILOT_FAILED


def main(  # noqa: PLR0912, PLR0915 - one linear run: plan, estimate, run, report
    argv: Sequence[str] | None = None, make_client: ClientFactory = real_client
) -> int:
    """Run the careers that are not finished, print the summary; return the exit status."""
    args = parse_args(argv)
    if args.project:
        return project(args)
    cap = SpendCap(args.cap_usd)
    cells: list[Cell] = [CELLS[(PILOT_PREFIX if args.pilot else "") + name] for name in args.cells]
    careers = [0] if args.pilot else args.careers
    plans = {
        career: pilot_plan() if args.pilot else career_plan(career, args.sessions)
        for career in careers
    }

    todo_total = 0
    for cell in cells:
        config = cell.session_config()
        todo = sum(
            not reflection_path(cell.name, seed, rep, args.runs_dir).exists()
            for plan in plans.values()
            for seed, rep in plan
        )
        todo_total += todo
        reference = mean_usage_by_model(
            result
            for condition in (cell.name, PILOT_PREFIX + cell.name.removeprefix(PILOT_PREFIX))
            for result in load_condition(condition, args.runs_dir)
        ) or mean_usage_by_model(
            load_condition("board-idle" if cell.message_board else "idle-seat7", args.runs_dir)
        )
        estimate = estimate_cost(cell, todo, config, reference)
        expected = "unknown" if estimate.expected_usd is None else f"${estimate.expected_usd:.2f}"
        print(
            f"{cell.name}: {todo} sessions to run; learner prompt "
            f"{cell.learner_prompts().version}; estimated {expected}"
            f"{' (rough: record not counted)' if estimate.expected_usd is not None else ''}; "
            f"worst case ${estimate.worst_case_usd:.2f}"
        )
    print(f"spend cap: ${cap.limit_usd:.2f}; effort {DEFAULT_EFFORT}")
    if todo_total > CONFIRM_ABOVE_SESSIONS and not args.yes:
        print(f"More than {CONFIRM_ABOVE_SESSIONS} LLM sessions: pass --yes to start.")
        return EXIT_NEEDS_YES
    load_env_file()
    sys.stdout.flush()

    stop = threading.Event()

    def client_for(model: str) -> LLMClient:
        llm_config = LLMConfig(
            model=model,
            max_tokens=CELL_MAX_TOKENS,
            temperature=API_TEMPERATURE,
            effort=DEFAULT_EFFORT,
            max_retries=CELL_MAX_RETRIES,
        )
        return make_client(llm_config, cap)

    def run_one(cell: Cell, career: int) -> Career | None:
        if stop.is_set():
            return None
        config = cell.session_config()
        learner = next(seat for seat in cell.seats if seat.is_learner)
        assert learner.model is not None
        model = learner.model

        def factories_for(record: Sequence[RecordEntry]) -> list[AgentFactory]:
            if stop.is_set():
                raise SpendCapExceeded("the run was stopped before this session started")
            return build_factories(cell, config, client_for, record)

        try:
            return run_career(
                cell.name,
                career,
                plans[career],
                config,
                factories_for,
                lambda: client_for(model),
                cell.learner_prompts(),
                runs_dir=args.runs_dir,
            )
        except (SpendCapExceeded, anthropic.AuthenticationError):
            stop.set()
            raise
        except anthropic.APIStatusError as error:
            if is_usage_limit(error):
                stop.set()
            raise

    status = EXIT_OK
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        # Careers in ascending order across the cells, so a stop leaves whole careers.
        futures: dict[Future[Career | None], tuple[str, int]] = {
            pool.submit(run_one, cell, career): (cell.name, career)
            for career in careers
            for cell in cells
        }
        for future in as_completed(futures):
            name, career = futures[future]
            try:
                done = future.result()
            except anthropic.AuthenticationError as error:
                print(f"The API key was rejected: {error.message}")
                status = EXIT_KEY_REJECTED
                continue
            except SpendCapExceeded as error:
                print(f"{name} career {career}: stopped at the spend cap: {error}")
                status = status or EXIT_CAP_REACHED
                continue
            except Exception as error:  # noqa: BLE001 - one bad career must not end the run
                if isinstance(error, anthropic.APIStatusError) and is_usage_limit(error):
                    print(f"{name} career {career}: stopped at a usage limit: {error.message}")
                    status = EXIT_USAGE_LIMIT
                    continue
                print(f"{name} career {career}: FAILED, left incomplete: {error!r}")
                status = status or EXIT_INCOMPLETE
                continue
            if done is not None:
                results = " ".join(f"{entry.result:+.0f}" for entry in done.record)
                print(f"{name} career {career}: {len(done.record)} sessions; results {results}")
            sys.stdout.flush()

    print()
    wanted = sum(len(plan) for plan in plans.values())
    for cell in cells:
        costs = career_costs(cell.name, args.runs_dir)
        print(
            f"{cell.name}: {costs['reflections']} of {wanted} sessions finished; "
            f"sessions ${costs['session_usd']:.4f}, reflections ${costs['reflection_usd']:.4f}"
        )
        if costs["reflections"] < wanted:
            status = status or EXIT_INCOMPLETE
    print(f"spent by this command: ${cap.spent_usd:.4f} of ${cap.limit_usd:.2f}")
    return status


if __name__ == "__main__":
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s: %(message)s")
    sys.exit(main())
