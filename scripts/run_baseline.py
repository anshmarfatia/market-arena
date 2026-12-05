"""Run classical baseline sessions and print mispricing per seed.

Usage: python scripts/run_baseline.py --agent belief --sessions 25
"""

from __future__ import annotations

import argparse
import statistics

from market_arena.agents import BeliefLearner, ZeroIntelligence
from market_arena.metrics import rad, rd
from market_arena.session import AgentFactory, run_session

FACTORIES: dict[str, AgentFactory] = {
    "zi": lambda seat, rng, params: ZeroIntelligence(rng, params),
    "belief": lambda seat, rng, params: BeliefLearner(params),
}


def main() -> None:
    """Run the sessions and print one row per seed plus the mean RAD."""
    parser = argparse.ArgumentParser()
    parser.add_argument("--agent", choices=sorted(FACTORIES), default="zi")
    parser.add_argument("--sessions", type=int, default=25)
    parser.add_argument("--seats", type=int, default=8)
    args = parser.parse_args()

    factories = [FACTORIES[args.agent]] * args.seats
    rads: list[float] = []
    print(f"{'seed':>4}  {'FV*':>7}  {'payoff':>7}  {'trades':>6}  {'RAD':>6}  {'RD':>7}")
    for seed in range(args.sessions):
        result = run_session(seed, factories, condition=f"{args.agent}-baseline")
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
