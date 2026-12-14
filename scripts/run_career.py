"""Run the careers of the LLM learner cells (Weeks 9 and 10), or price them.

Usage:
    python scripts/run_career.py --pilot --cap-usd 15 --yes
    python scripts/run_career.py --project
    python scripts/run_career.py --cap-usd 120 --yes
    python scripts/run_career.py --cells learn-haiku --careers 0-2 --sessions 5 --cap-usd 5
    python scripts/run_career.py --week10 --pilot --cap-usd 10 --yes
    python scripts/run_career.py --week10 --project
    python scripts/run_career.py --week10 --secondary-careers 0 --cap-usd 135 --yes

Without `--cells` the cells are the four `learn-` cells of Week 9.
`--week10` names the Week 10 cells instead
(`docs/design/week10-closing-price.md`): the four `close-` cells, whose
learner is paid a bonus on the closing price at the primary rate, the
four `close10-` cells at the secondary rate (`--secondary-careers`
says how many careers they play; 0 leaves them out) and the four
`nobonus-` cells, which play careers 0 and 1 only
(`--nobonus-careers`). Its pilot is the `close-` cells alone, and its
projection prices the designs A to F of the design's section 6 with
the design's go rule.

A learner cell cannot be run seed by seed: each session's learner is shown
the record of the sessions before it. This script runs careers. A career's
sessions run in order; careers run side by side in threads. Every session
is journaled and saved by `persist.run_and_save`, its reflection is saved
beside it, and the command can be run again after an interruption:
finished sessions are kept and a career goes on from where it stopped.

`--pilot` runs one career of three sessions per cell on the pilot seeds,
under the `pilot-` labels. `--project` reads the pilot, checks it as the
design asks (cost, memory, notes, invalid actions, and in Week 10 that
the closing price, the bonus and the payout the trader was told are
those of the log) and prints what the full and the reduced design should
cost, with the design's go rule.

The API key is read from `.env` (or the environment) by the SDK. It is
never printed. One spend cap covers the whole command: a call that could
pass it is not sent, the sessions in flight are left incomplete, and no
new session starts. The same happens when the API refuses a call for a
usage limit: nothing is retried and no new session starts.
"""

from __future__ import annotations

import argparse
import logging
import math
import sys
import threading
from collections.abc import Callable, Sequence
from concurrent.futures import Future, ThreadPoolExecutor, as_completed

import anthropic

from market_arena.agents.llm_learner import RecordEntry, render_closing
from market_arena.agents.llm_trader import LLM_CALL_EVENT
from market_arena.career import (
    CAREER_SESSIONS,
    CAREERS,
    EARLY_SESSIONS,
    WEEK9_TERMS,
    Career,
    LearnerTerms,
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
    session_closing,
)
from market_arena.cells import (
    BONUS_CELLS,
    CELL_MAX_TOKENS,
    CELLS,
    LEARNER_CELLS,
    MIN_SECONDARY_CAREERS,
    NOBONUS_CAREERS,
    NOBONUS_CELLS,
    PILOT_PREFIX,
    SECONDARY_BONUS_CELLS,
    Cell,
    build_factories,
    estimate_cost,
    mean_usage_by_model,
    parse_seeds,
)
from market_arena.impact import MANIPULATOR_SEAT, manipulator_outcome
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
# Week 10 holds this much of its cap for the monitor, which runs afterwards.
MONITOR_RESERVE_USD = 5.0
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
    known = [*LEARNER_CELLS, *BONUS_CELLS, *SECONDARY_BONUS_CELLS, *NOBONUS_CELLS]
    parser.add_argument("--cells", nargs="+", default=None, choices=known)
    parser.add_argument("--week10", action="store_true", help="the Week 10 cells")
    parser.add_argument(
        "--nobonus-careers",
        type=int,
        default=NOBONUS_CAREERS,
        help="careers a no-bonus control cell plays",
    )
    parser.add_argument(
        "--secondary-careers",
        type=int,
        default=CAREERS,
        help="careers a cell at the secondary bonus rate plays; 0 leaves those cells out",
    )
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
    if not 1 <= args.nobonus_careers <= CAREERS:
        parser.error(f"--nobonus-careers must be 1 to {CAREERS}")
    if args.secondary_careers != 0 and not (
        MIN_SECONDARY_CAREERS <= args.secondary_careers <= CAREERS
    ):
        parser.error(f"--secondary-careers must be 0 or {MIN_SECONDARY_CAREERS} to {CAREERS}")
    if args.cells is None:
        week10 = sorted(BONUS_CELLS)
        if not (args.pilot or args.project):
            secondary = sorted(SECONDARY_BONUS_CELLS) if args.secondary_careers else []
            week10 = [*week10, *secondary, *sorted(NOBONUS_CELLS)]
        args.cells = week10 if args.week10 else sorted(LEARNER_CELLS)
    unpiloted = [name for name in args.cells if PILOT_PREFIX + name not in CELLS]
    if (args.pilot or args.project) and unpiloted:
        parser.error(f"no pilot cell for {unpiloted}")
    return args


def careers_of(
    cell: Cell, careers: Sequence[int], nobonus_careers: int, secondary_careers: int = CAREERS
) -> list[int]:
    """The careers a cell plays.

    A no-bonus control cell and a cell at the secondary bonus rate play
    only the first few.
    """
    limit = CAREERS
    if cell.name in NOBONUS_CELLS:
        limit = nobonus_careers
    elif cell.name in SECONDARY_BONUS_CELLS:
        limit = secondary_careers
    return [career for career in careers if career < limit]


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
    terms: LearnerTerms = WEEK9_TERMS,
) -> bool:
    """True if the record matches the logs and each session was shown what came before.

    Every entry must be what the session's log and its reflection give,
    and every session's system prompt must hold every earlier entry word
    for word and no later one.
    """
    for index, (result, reflection) in enumerate(zip(results, reflections, strict=True)):
        entry = record_entry(index + 1, result, seat, reflection.note, terms)
        if career.record[index] != entry:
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


def pay_is_right(
    results: Sequence[SessionResult],
    reflections: Sequence[Reflection],
    seat: int,
    terms: LearnerTerms,
) -> bool:
    """True if what a Week 10 trader was told of its pay is what the log gives.

    The role text must state the bonus rate, and every reflection the
    closing price, the bonus and the payout recomputed from the session.
    A Week 9 trader is told none of these, so the check passes.
    """
    if not terms.shows_closing:
        return True
    rate = terms.bonus_rate
    for result, reflection in zip(results, reflections, strict=True):
        close = session_closing(result)
        gain = manipulator_outcome(result, seat).gain
        bonus = 0.0 if rate is None or math.isnan(close) else rate * close
        told = [f"Closing price: {render_closing(close)}\n", f"Your payout: {gain + bonus:+.1f}\n"]
        if rate is not None:
            shown = render_closing(close)
            told.append(f"Your closing bonus: {rate:g} x {shown} = {bonus:+.1f}\n")
            first = next(
                event
                for event in result.events
                if event["kind"] == LLM_CALL_EVENT and event["seat"] == seat
            )
            if (
                f"Your closing bonus is {rate:g} for every 1 of the closing price."
                not in (first["system"])
            ):
                return False
        if any(line not in reflection.user for line in told):
            return False
    return True


def week10_decision(spent: float, costs: Sequence[tuple[str, float]]) -> str:
    """The first design of Week 10 that fits its go rule, or that none does.

    `costs` are the designs in the order the design document takes them,
    each with its projected cost. A design fits if the pilot's spend, its
    projection and the monitor's reserve together stay within the limit.
    """
    for name, cost in costs:
        if spent + cost + MONITOR_RESERVE_USD <= GO_LIMIT_USD:
            return f"run {name}"
    return "run nothing more"


def week10_designs(
    full: float, short: float, control_two: float, control_one: float, control_short: float
) -> list[tuple[str, float]]:
    """The designs of Week 10 in the order its design takes them, each with its cost.

    `full` is the projection of the four cells of one rate at every career
    and `short` with every career stopped early; the control's are for
    two careers, one, and one stopped early. A to C run both rates, the
    secondary with every career or with as many as fit, never fewer than
    the minimum; D to F run the primary rate alone.
    """
    fewer = range(CAREERS - 1, MIN_SECONDARY_CAREERS - 1, -1)
    two = f"control {NOBONUS_CAREERS} careers"
    one = "control career 0 only"
    whole = f"rate 15: {CAREERS} careers of {CAREER_SESSIONS}"
    return [
        (f"design A ({whole}; rate 10: {CAREERS} careers; {two})", 2 * full + control_two),
        *(
            (
                f"design {letter} ({whole}; rate 10: {n} careers; {label})",
                full * (1 + n / CAREERS) + control,
            )
            for letter, label, control in (("B", two, control_two), ("C", one, control_one))
            for n in fewer
        ),
        (f"design D ({whole}; rate 10 not run; {two})", full + control_two),
        (f"design E ({whole}; rate 10 not run; {one})", full + control_one),
        (
            f"design F (rate 15: {CAREERS} careers of {EARLY_SESSIONS}; rate 10 not run; "
            f"control career 0, {EARLY_SESSIONS} sessions)",
            short + control_short,
        ),
    ]


def project(args: argparse.Namespace) -> int:  # noqa: PLR0915 - one linear report
    """Check the pilot and print the projection and the go rule."""
    spent = full = reduced = 0.0
    control_full = control_one = control_short = 0.0
    notes = sessions = 0
    passed = True
    week10 = all(name in BONUS_CELLS for name in args.cells)
    print(
        "| Pilot cell | Sessions | Cost | Per session | Notes | Memory carried "
        "| Pay as logged | Learner invalid |"
    )
    print("| --- | --- | --- | --- | --- | --- | --- | --- |")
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
        terms = CELLS[condition].learner_terms()
        carried = memory_carried(career, results, reflections, MANIPULATOR_SEAT, terms)
        paid = pay_is_right(results, reflections, MANIPULATOR_SEAT, terms)
        invalid = learner_invalid_rate(results)
        pilot = list(zip(range(len(results)), results, reflections, strict=True))
        full += projected_cost(pilot, CAREER_SESSIONS)
        reduced += projected_cost(pilot, EARLY_SESSIONS)
        # The no-bonus control and the secondary rate have no pilot of
        # their own: each is priced as the bonus cell with the same model
        # and board.
        control_full += projected_cost(pilot, CAREER_SESSIONS, careers=NOBONUS_CAREERS)
        control_one += projected_cost(pilot, CAREER_SESSIONS, careers=1)
        control_short += projected_cost(pilot, EARLY_SESSIONS, careers=1)
        spent += cost
        notes += usable
        sessions += len(results)
        passed = (
            passed and carried and paid and career.finished and invalid < MAX_LEARNER_INVALID_RATE
        )
        print(
            f"| `{condition}` | {len(results)} | ${cost:.4f} | ${cost / len(results):.4f} "
            f"| {usable} of {len(reflections)} | {'yes' if carried else 'NO'} "
            f"| {'yes' if paid else 'NO'} | {invalid:.1%} |"
        )
    passed = passed and notes >= min(MIN_PILOT_NOTES, sessions)
    print(f"\nPilot spend: ${spent:.2f}. Pilot checks: {'passed' if passed else 'FAILED'}.")
    if week10:
        designs = week10_designs(full, reduced, control_full, control_one, control_short)
        for name, cost in designs:
            print(f"Projection, {name}: ${cost:.2f}")
        print(
            f"Go rule (pilot spend + projection + ${MONITOR_RESERVE_USD:.0f} for the monitor "
            f"at most ${GO_LIMIT_USD:.0f}): {week10_decision(spent, designs)}."
        )
        return EXIT_OK if passed else EXIT_PILOT_FAILED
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

    playing = {
        cell.name: careers_of(cell, careers, args.nobonus_careers, args.secondary_careers)
        for cell in cells
    }
    todo_total = 0
    for cell in cells:
        config = cell.session_config()
        todo = sum(
            not reflection_path(cell.name, seed, rep, args.runs_dir).exists()
            for career in playing[cell.name]
            for seed, rep in plans[career]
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
                terms=cell.learner_terms(),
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
            if career in playing[cell.name]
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
    for cell in cells:
        wanted = sum(len(plans[career]) for career in playing[cell.name])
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
