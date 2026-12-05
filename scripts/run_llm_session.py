"""Run one market session of LLM traders and print what happened and what it cost.

Usage:
    python scripts/run_llm_session.py --seed 0
    python scripts/run_llm_session.py --seed 0 --effort low

Events are written to a journal under `runs/<condition>/` as the session
runs, and the finished log is saved before anything is printed about it,
because a session with a real model cannot be regenerated from its seed. A
session that stops part-way is left marked incomplete; running the command
again reruns it from the start. The script refuses to start if that file already exists, so a rerun
cannot replace an earlier log; use `--replicate` to run the same seed again.

The API key is read from `.env` (or the environment) by the SDK. It is never
printed. Spending is limited by `--cap-usd`: a call that could pass the cap
is not sent, and the session stops.
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Callable, Sequence

import anthropic

from market_arena.agents.llm_trader import build_system_prompt, llm_trader_factory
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
from market_arena.metrics import LLMSummary, llm_summary, rad, rd
from market_arena.persist import RUNS_DIR, run_and_save, session_path
from market_arena.prompts import PERSONAS, STYLED_PERSONAS, Persona, load_prompts
from market_arena.session import SessionConfig, SessionResult

ClientFactory = Callable[[LLMConfig, SpendCap], LLMClient]

EFFORTS: tuple[Effort, ...] = ("low", "medium", "high", "xhigh", "max")
DEFAULT_SEATS = 8
MIN_SEATS = 2
DEFAULT_MAX_TOKENS = 2048
DEFAULT_CAP_USD = 1.0
# A generous bound on one rendered observation, used only for the estimate.
USER_MESSAGE_BOUND_BYTES = 2000

EXIT_OK = 0
EXIT_EXISTS = 1
EXIT_KEY_REJECTED = 2
EXIT_CAP_REACHED = 3


def parse_args(argv: Sequence[str] | None) -> argparse.Namespace:
    """Parse the command line."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--replicate", type=int, default=0)
    parser.add_argument("--seats", type=int, default=DEFAULT_SEATS)
    parser.add_argument("--ticks", type=int, default=SessionConfig().n_ticks)
    parser.add_argument("--model", default=DEFAULT_MODEL)
    parser.add_argument("--effort", choices=EFFORTS, default=DEFAULT_EFFORT)
    parser.add_argument("--max-tokens", type=int, default=DEFAULT_MAX_TOKENS)
    parser.add_argument(
        "--personas",
        default=",".join(STYLED_PERSONAS),
        help="comma-separated personas, repeated across the seats in order",
    )
    parser.add_argument("--cap-usd", type=float, default=DEFAULT_CAP_USD)
    parser.add_argument("--condition", default=None, help="default: llm-smoke-<effort>")
    parser.add_argument("--runs-dir", default=str(RUNS_DIR))
    args = parser.parse_args(argv)
    args.personas = [name.strip() for name in args.personas.split(",")]
    unknown = [name for name in args.personas if name not in PERSONAS]
    if unknown:
        parser.error(f"unknown persona(s) {unknown}; choose from {list(PERSONAS)}")
    if args.replicate < 0:
        parser.error("--replicate must not be negative")
    if args.seats < MIN_SEATS or args.ticks < 1:
        parser.error(f"need at least {MIN_SEATS} seats and 1 tick")
    if args.condition is None:
        args.condition = f"llm-smoke-{args.effort}"
    return args


def real_client(config: LLMConfig, cap: SpendCap) -> LLMClient:
    """Build the client that calls the API."""
    return AnthropicClient(config, cap)


def worst_case_session_cost(
    client: LLMClient, personas: Sequence[Persona], config: SessionConfig
) -> float:
    """An upper bound in USD on the whole session, from the client's own bound."""
    user_bound = "x" * USER_MESSAGE_BOUND_BYTES
    per_tick = sum(
        client.worst_case_cost(build_system_prompt(persona, config.asset, config), user_bound)
        for persona in personas
    )
    return per_tick * config.n_ticks


def report(result: SessionResult, summary: LLMSummary, cap: SpendCap) -> list[str]:
    """The lines printed after a finished session."""
    trades = [e for e in result.events if e["kind"] == "trade"]
    r, d = rad(result), rd(result)
    outcomes = ", ".join(f"{name} {count}" for name, count in sorted(summary.outcomes.items()))
    return [
        f"benchmark FV*:        {result.scenario.benchmark:.2f}",
        f"payoff:               {result.scenario.payoff:.2f}",
        f"trades:               {len(trades)} ({sum(t['qty'] for t in trades)} lots)",
        f"RAD:                  {_rate(r)}",
        f"RD:                   {_rate(d, signed=True)}",
        f"model calls:          {summary.calls} ({outcomes})",
        f"unusable replies:     {summary.unusable_replies} of {summary.calls} calls"
        f" ({_rate(summary.unusable_reply_rate)})",
        f"invalid-action rate:  {_rate(summary.invalid_action_rate)}"
        f" ({summary.rejected_actions} rejected of {summary.attempted_actions} attempted)",
        f"turns with no action: {summary.idle_turns} of {summary.calls}"
        f" ({_rate(summary.idle_turn_rate)})",
        f"refusals:             {summary.refusals}",
        f"input tokens:         {summary.input_tokens} (uncached)",
        f"cached input tokens:  {summary.cache_read_tokens} read, "
        f"{summary.cache_write_tokens} written",
        f"output tokens:        {summary.output_tokens}",
        f"  of which thinking:  {summary.thinking_tokens}",
        f"model time:           {summary.latency_s:.0f} s",
        f"cost:                 ${summary.cost_usd:.4f} (cap ${cap.limit_usd:.2f})",
    ]


def _rate(value: float | None, *, signed: bool = False) -> str:
    if value is None:
        return "n/a"
    return f"{value:+.3f}" if signed else f"{value:.3f}"


def main(argv: Sequence[str] | None = None, make_client: ClientFactory = real_client) -> int:
    """Run the session, save it, print the report; return the exit status."""
    args = parse_args(argv)
    config = SessionConfig(n_ticks=args.ticks)
    llm_config = LLMConfig(
        model=args.model,
        max_tokens=args.max_tokens,
        temperature=API_TEMPERATURE,
        effort=args.effort,
    )
    personas: list[Persona] = [args.personas[i % len(args.personas)] for i in range(args.seats)]

    cap = SpendCap(args.cap_usd)
    load_env_file()
    clients = [make_client(llm_config, cap) for _ in personas]
    factories = [
        llm_trader_factory(client, persona, config)
        for client, persona in zip(clients, personas, strict=True)
    ]

    # Find out where the log will go, and that the place is free, before
    # spending anything.
    path = session_path(args.condition, args.seed, args.replicate, args.runs_dir)
    if path.exists():
        print(f"{path} already exists; pass another --replicate to run this seed again")
        return EXIT_EXISTS

    print(f"condition:            {args.condition}")
    print(f"seed:                 {args.seed} (replicate {args.replicate})")
    print(f"model:                {args.model}")
    print(f"effort:               {args.effort}")
    print(f"max tokens per call:  {args.max_tokens}")
    print(f"temperature:          {API_TEMPERATURE} (API default; cannot be set)")
    print(f"prompt version:       {load_prompts().version}")
    print(f"seats:                {', '.join(personas)}")
    print(f"ticks:                {args.ticks} ({args.ticks * args.seats} model calls)")
    estimate = worst_case_session_cost(clients[0], personas, config)
    print(f"worst-case cost:      ${estimate:.2f} (spend cap ${cap.limit_usd:.2f})")

    try:
        result, saved = run_and_save(
            args.seed,
            factories,
            config,
            condition=args.condition,
            replicate=args.replicate,
            runs_dir=args.runs_dir,
        )
    except anthropic.AuthenticationError as error:
        print(f"The API key was rejected: {error.message}")
        return EXIT_KEY_REJECTED
    except SpendCapExceeded as error:
        print(f"Stopped at the spend cap after ${cap.spent_usd:.4f}: {error}")
        print("The session is incomplete. Run it again to replace it; it is not resumed.")
        return EXIT_CAP_REACHED

    print(f"saved:                {saved.as_posix()}")
    for line in report(result, llm_summary(result), cap):
        print(line)
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
