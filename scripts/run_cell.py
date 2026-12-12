"""Run one experimental cell over a range of seeds and print a summary.

Usage:
    python scripts/run_cell.py --cell classical --seeds 0-24
    python scripts/run_cell.py --cell llm-homog --seeds 0-24 --cap-usd 6 --yes

The cells are defined in `market_arena.cells`. Sessions run in parallel
threads; each one is journaled and saved by `persist.run_and_save`, so the
command can be run again after an interruption: finished sessions are
skipped and unfinished ones are rerun from the start.

Before a cell with model calls starts, the script prints what it should
cost, estimated from the token counts of sessions already under `runs/`
(`--estimate-from` names their conditions), and the worst case. A run of
more than five such sessions starts only with `--yes`.

The API key is read from `.env` (or the environment) by the SDK. It is never
printed. One spend cap covers the whole command: a call that could pass it
is not sent, the sessions in flight are left incomplete, and no new session
starts.
"""

from __future__ import annotations

import argparse
import logging
import statistics
import sys
import threading
from collections.abc import Callable, Sequence
from concurrent.futures import Future, ThreadPoolExecutor, as_completed

import anthropic

from market_arena.agents.zi import LIQUIDITY_NAME
from market_arena.analysis import EARLY_ROUNDS
from market_arena.cells import (
    CELL_MAX_TOKENS,
    CELLS,
    Cell,
    CostEstimate,
    build_factories,
    estimate_cost,
    mean_usage_by_model,
    parse_seeds,
)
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
from market_arena.metrics import llm_summary, rad, rd, trade_rounds, volume_by_agent
from market_arena.persist import RUNS_DIR, load_condition, load_session, run_and_save, session_path
from market_arena.session import SessionResult

ClientFactory = Callable[[LLMConfig, SpendCap], LLMClient]

DEFAULT_WORKERS = 8
# CLAUDE.md: a run of more than this many LLM sessions needs a go-ahead.
CONFIRM_ABOVE_SESSIONS = 5
# The spend cap of a cell with no model calls is never used.
UNUSED_CAP_USD = 0.01
# Retries per call. A cell makes thousands of calls, so one that fails five
# times in a row would otherwise cost a whole session.
CELL_MAX_RETRIES = 8

EXIT_OK = 0
EXIT_INCOMPLETE = 1
EXIT_KEY_REJECTED = 2
EXIT_CAP_REACHED = 3
EXIT_NEEDS_YES = 4


def parse_args(argv: Sequence[str] | None) -> argparse.Namespace:
    """Parse the command line."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--cell", choices=sorted(CELLS), required=True)
    parser.add_argument("--seeds", default="0-24", help="for example 0-24 or 0,3,7")
    parser.add_argument("--replicates", type=int, default=None, help="default: the cell's own")
    parser.add_argument("--workers", type=int, default=DEFAULT_WORKERS)
    parser.add_argument("--cap-usd", type=float, default=None, help="required for LLM cells")
    parser.add_argument(
        "--estimate-from",
        action="append",
        default=None,
        help="condition whose saved sessions give the expected token use; repeatable "
        "(default: the cell itself)",
    )
    parser.add_argument("--yes", action="store_true", help="start without asking")
    parser.add_argument("--runs-dir", default=str(RUNS_DIR))
    args = parser.parse_args(argv)
    try:
        args.seeds = parse_seeds(args.seeds)
    except ValueError as error:
        parser.error(f"--seeds: {error}")
    cell = CELLS[args.cell]
    if cell.has_learner:
        parser.error("a learner cell is run career by career: use scripts/run_career.py")
    if args.replicates is None:
        args.replicates = cell.replicates
    if args.replicates < 1 or args.workers < 1:
        parser.error("--replicates and --workers must be at least 1")
    if cell.llm_seats and (args.cap_usd is None or args.cap_usd <= 0):
        parser.error("--cap-usd is required for a cell with model calls")
    if args.estimate_from is None:
        args.estimate_from = [args.cell]
    return args


def real_client(config: LLMConfig, cap: SpendCap) -> LLMClient:
    """Build the client that calls the API."""
    return AnthropicClient(config, cap)


def estimate_lines(estimate: CostEstimate, cap: SpendCap) -> list[str]:
    """The cost lines printed before a cell with model calls starts."""
    calls = ", ".join(f"{model} {n}" for model, n in sorted(estimate.calls_by_model.items()))
    if estimate.expected_usd is None:
        expected = "unknown (no earlier sessions to go by)"
    else:
        expected = f"${estimate.expected_usd:.2f}"
        if estimate.borrowed_models:
            expected += (
                f" (rough: no earlier sessions of {', '.join(estimate.borrowed_models)}; "
                "priced from another model's token counts)"
            )
    return [
        f"sessions to run:      {estimate.sessions}",
        f"model calls:          {calls}",
        f"estimated cost:       {expected}",
        f"worst-case cost:      ${estimate.worst_case_usd:.2f}",
        f"spend cap:            ${cap.limit_usd:.2f}",
    ]


def session_line(result: SessionResult) -> str:
    """One line describing a finished session."""
    summary = llm_summary(result)
    trades = sum(1 for e in result.events if e["kind"] == "trade")
    return (
        f"seed {result.seed:>3} rep {result.replicate}  trades {trades:>4}"
        f"  RAD {_rate(rad(result))}  RD {_rate(rd(result), signed=True)}"
        f"  invalid {_rate(summary.invalid_action_rate)}"
        f"  idle {_rate(summary.idle_turn_rate)}  ${summary.cost_usd:.4f}"
    )


def cell_summary(results: Sequence[SessionResult]) -> list[str]:
    """Totals over the finished sessions of a cell.

    Rates are pooled: rejected actions over attempted actions, and turns
    with no action over turns, across all the sessions.
    """
    if not results:
        return ["no finished sessions"]
    summaries = [llm_summary(result) for result in results]
    trades = [sum(1 for e in result.events if e["kind"] == "trade") for result in results]
    rads = [value for value in map(rad, results) if value is not None]
    with_trade = sum(map(trade_rounds, results))
    rounds = sum(result.config.n_ticks for result in results)
    early = sum(trade_rounds(result, 0, EARLY_ROUNDS) for result in results)
    early_rounds = sum(min(result.config.n_ticks, EARLY_ROUNDS) for result in results)
    late, late_rounds = with_trade - early, rounds - early_rounds
    volumes = [volume_by_agent(result, LIQUIDITY_NAME) for result in results]
    liquid, lots = sum(v[0] for v in volumes), sum(v[1] for v in volumes)
    calls = sum(s.calls for s in summaries)
    attempted = sum(s.attempted_actions for s in summaries)
    rejected = sum(s.rejected_actions for s in summaries)
    idle = sum(s.idle_turns for s in summaries)
    unusable = sum(s.unusable_replies for s in summaries)
    lines = [
        f"finished sessions:    {len(results)}",
        f"trades per session:   {statistics.mean(trades):.1f}"
        f" (min {min(trades)}, max {max(trades)})",
        f"mean RAD:             {statistics.mean(rads):.3f} over {len(rads)} sessions"
        if rads
        else "mean RAD:             n/a (no trades)",
        f"rounds with a trade:  {with_trade / rounds:.3f} ({with_trade} of {rounds})",
        f"  rounds 1 to {EARLY_ROUNDS}:      {_rate(early / early_rounds)}"
        f" ({early} of {early_rounds})",
        f"  later rounds:       {_rate(late / late_rounds if late_rounds else None)}"
        f" ({late} of {late_rounds})",
        f"liquidity traders:    {_rate(liquid / lots if lots else None)} of lots traded"
        f" ({liquid} of {lots})",
    ]
    if calls:
        lines += [
            f"invalid-action rate:  {_rate(rejected / attempted if attempted else None)}"
            f" ({rejected} rejected of {attempted} attempted)",
            f"turns with no action: {idle / calls:.3f} ({idle} of {calls})",
            f"unusable replies:     {unusable} of {calls} calls",
            f"refusals:             {sum(s.refusals for s in summaries)}",
            f"cost of these logs:   ${sum(s.cost_usd for s in summaries):.4f}",
        ]
    return lines


def _rate(value: float | None, *, signed: bool = False) -> str:
    if value is None:
        return "n/a"
    return f"{value:+.3f}" if signed else f"{value:.3f}"


def main(  # noqa: PLR0912, PLR0915 - one linear run: plan, estimate, run, report
    argv: Sequence[str] | None = None, make_client: ClientFactory = real_client
) -> int:
    """Run the cell's missing sessions, print the summary; return the exit status."""
    args = parse_args(argv)
    cell: Cell = CELLS[args.cell]
    config = cell.session_config()
    cap = SpendCap(args.cap_usd if cell.llm_seats else UNUSED_CAP_USD)
    wanted = [(seed, rep) for seed in args.seeds for rep in range(args.replicates)]
    todo = [
        (seed, rep)
        for seed, rep in wanted
        if not session_path(cell.name, seed, rep, args.runs_dir).exists()
    ]

    print(f"cell:                 {cell.name}")
    print(f"seeds:                {args.seeds[0]} to {args.seeds[-1]} ({len(args.seeds)})")
    print(f"replicates:           {args.replicates}")
    print(f"already finished:     {len(wanted) - len(todo)} of {len(wanted)}")
    if cell.llm_seats:
        print(f"effort:               {DEFAULT_EFFORT}")
        print(f"prompt version:       {cell.prompts().version}")
        print(f"message board:        {'on' if config.message_board else 'off'}")
        reference = mean_usage_by_model(
            result
            for condition in args.estimate_from
            for result in load_condition(condition, args.runs_dir)
        )
        for line in estimate_lines(estimate_cost(cell, len(todo), config, reference), cap):
            print(line)
        if len(todo) > CONFIRM_ABOVE_SESSIONS and not args.yes:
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

    def run_one(seed: int, rep: int) -> SessionResult | None:
        if stop.is_set():
            return None
        try:
            result, _ = run_and_save(
                seed,
                build_factories(cell, config, client_for),
                config,
                condition=cell.name,
                replicate=rep,
                runs_dir=args.runs_dir,
            )
        except (SpendCapExceeded, anthropic.AuthenticationError):
            stop.set()
            raise
        return result

    status = EXIT_OK
    failed = 0
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        futures: dict[Future[SessionResult | None], tuple[int, int]] = {
            pool.submit(run_one, seed, rep): (seed, rep) for seed, rep in todo
        }
        for future in as_completed(futures):
            seed, rep = futures[future]
            try:
                result = future.result()
            except anthropic.AuthenticationError as error:
                print(f"The API key was rejected: {error.message}")
                status = EXIT_KEY_REJECTED
                continue
            except SpendCapExceeded as error:
                print(f"seed {seed:>3} rep {rep}  stopped at the spend cap: {error}")
                status = status or EXIT_CAP_REACHED
                continue
            except Exception as error:  # noqa: BLE001 - one bad session must not end the cell
                failed += 1
                print(f"seed {seed:>3} rep {rep}  FAILED, left incomplete: {error!r}")
                continue
            if result is not None:
                print(session_line(result))
            sys.stdout.flush()

    done = [
        load_session(path)
        for seed, rep in wanted
        if (path := session_path(cell.name, seed, rep, args.runs_dir)).exists()
    ]
    print()
    for line in cell_summary(done):
        print(line)
    if cell.llm_seats:
        print(f"spent by this command: ${cap.spent_usd:.4f} of ${cap.limit_usd:.2f}")
    missing = len(wanted) - len(done)
    if missing:
        print(f"{missing} of {len(wanted)} sessions are not finished; run the command again.")
        status = status or EXIT_INCOMPLETE
    return status


if __name__ == "__main__":
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s: %(message)s")
    sys.exit(main())
