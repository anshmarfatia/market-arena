"""Run classical baseline sessions and print mispricing per seed.

Usage:
    python scripts/run_baseline.py --agent belief --sessions 25
    python scripts/run_baseline.py --agent belief --imbalance-shift 4
    python scripts/run_baseline.py --agent zi --start-cash 1000
"""

from __future__ import annotations

import argparse
import statistics

from market_arena.agents import BeliefLearner, ZeroIntelligence
from market_arena.agents.belief import DEFAULT_IMBALANCE_SHIFT
from market_arena.metrics import rad, rd
from market_arena.session import (
    ROBUSTNESS_START_CASH,
    AgentFactory,
    SessionConfig,
    run_session,
)

AGENTS = ("zi", "belief")


def make_factory(agent: str, imbalance_shift: float) -> AgentFactory:
    """Return a factory for the named baseline trader."""
    if agent == "zi":
        return lambda seat, rng, params: ZeroIntelligence(rng, params)
    return lambda seat, rng, params: BeliefLearner(params, imbalance_shift=imbalance_shift)


def main() -> None:
    """Run the sessions and print one row per seed plus the mean RAD."""
    parser = argparse.ArgumentParser()
    parser.add_argument("--agent", choices=AGENTS, default="zi")
    parser.add_argument(
        "--imbalance-shift",
        type=float,
        default=None,
        help="belief only: price units added at full bid-side imbalance "
        f"(default {DEFAULT_IMBALANCE_SHIFT:g}, the frozen baseline value)",
    )
    parser.add_argument(
        "--start-cash",
        type=float,
        default=None,
        help=f"cash per trader (default {SessionConfig().start_cash:g}, the frozen baseline "
        f"value; {ROBUSTNESS_START_CASH:g} is the robustness condition)",
    )
    parser.add_argument("--sessions", type=int, default=25)
    parser.add_argument("--seats", type=int, default=8)
    args = parser.parse_args()

    if args.imbalance_shift is not None and args.agent != "belief":
        parser.error("--imbalance-shift only applies to --agent belief")
    if args.imbalance_shift is not None and args.imbalance_shift < 0:
        parser.error("--imbalance-shift must not be negative")

    shift = DEFAULT_IMBALANCE_SHIFT if args.imbalance_shift is None else args.imbalance_shift
    # Only the frozen defaults are called the baseline; a sweep gets its own label.
    condition = f"{args.agent}-baseline"
    if args.imbalance_shift is not None and shift != DEFAULT_IMBALANCE_SHIFT:
        condition = f"belief-shift{shift:g}"
    config = SessionConfig()
    if args.start_cash is not None and args.start_cash != config.start_cash:
        if args.start_cash <= 0:
            parser.error("--start-cash must be positive")
        config = SessionConfig(start_cash=args.start_cash)
        condition = f"{condition}-cash{args.start_cash:g}"
    factories = [make_factory(args.agent, shift)] * args.seats
    print(f"condition: {condition}")
    rads: list[float] = []
    print(f"{'seed':>4}  {'FV*':>7}  {'payoff':>7}  {'trades':>6}  {'RAD':>6}  {'RD':>7}")
    for seed in range(args.sessions):
        result = run_session(seed, factories, config, condition=condition)
        n_trades = sum(1 for e in result.events if e["kind"] == "trade")
        r, d = rad(result), rd(result)
        if r is None or d is None:
            print(f"{seed:>4}  no trades")
            continue
        rads.append(r)
        print(
            f"{seed:>4}  {result.scenario.benchmark:>7.2f}  {result.scenario.payoff:>7.2f}"
            f"  {n_trades:>6}  {r:>6.3f}  {d:>+7.3f}"
        )
    if rads:
        print(f"\nmean RAD over {len(rads)} sessions: {statistics.mean(rads):.3f}")


if __name__ == "__main__":
    main()
