"""Export the round-by-round mid-quote path of the large pump for its figure.

Usage:
    python scripts/figures/export_pump_path.py

Reads the saved sessions of `pump-large` and `idle-seat7` under `runs/`
(seeds 0 to 49) and writes `docs/figures/data/pump_large_path.json`, the
small file that `make_figures.py` plots. Session logs are not in the
repository, so the figure is drawn from this file.

For each round the file holds, over the seeds that have a mid-quote in
every session used (a round with no such seed is left out):

- `attack` and `control`: the mean over seeds of the mid-quote over FV*,
  for the attack session and for the mean of control replicates 0 and 1;
- `difference`: the mean over seeds of attack minus control, over FV*,
  with its 95% bootstrap interval. This is the Week 4 primary measure
  taken one round at a time;
- `floor`: the same for control replicate 2 minus the mean of replicates
  0 and 1, the sampling noise of the measure.

Nothing here calls a model.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from statistics import fmean

from market_arena.analysis import Interval, by_seed, mean_interval
from market_arena.cells import IDLE_CELL
from market_arena.impact import (
    CONTROL_REPLICATES,
    PUMP_WINDOW,
    SeriesCache,
    Window,
    floor_by_seed,
    impacts_by_seed,
)
from market_arena.persist import RUNS_DIR, load_condition

ATTACK_CELL = "pump-large"
DEFAULT_OUTPUT = Path("docs/figures/data/pump_large_path.json")
EXIT_OK = 0
EXIT_MISSING = 1


def as_dict(interval: Interval) -> dict[str, float | int]:
    """An interval as plain JSON values."""
    return {
        "estimate": interval.estimate,
        "low": interval.low,
        "high": interval.high,
        "n": interval.n,
    }


def main(argv: list[str] | None = None) -> int:
    """Write the path file; return the exit status."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--runs-dir", type=Path, default=RUNS_DIR)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    args = parser.parse_args(argv)

    attacks = load_condition(ATTACK_CELL, args.runs_dir)
    controls = load_condition(IDLE_CELL, args.runs_dir)
    if not attacks or not controls:
        print(f"No sessions of {ATTACK_CELL} or {IDLE_CELL} under {args.runs_dir}")
        return EXIT_MISSING

    cache = SeriesCache()
    control_groups = by_seed(controls)
    n_ticks = attacks[0].config.n_ticks
    rounds = []
    for tick in range(n_ticks):
        window = Window(tick, tick + 1)
        difference = impacts_by_seed(attacks, controls, window, cache=cache)
        floor = floor_by_seed(controls, window, cache=cache)
        attack_levels, control_levels = [], []
        for session in attacks:
            if session.seed not in difference:
                continue
            chosen = [
                control
                for control in control_groups[session.seed]
                if control.replicate in CONTROL_REPLICATES
            ]
            benchmark = session.scenario.benchmark
            attack_price = cache.get(session)[tick]
            control_prices = [cache.get(control)[tick] for control in chosen]
            if attack_price is None or any(price is None for price in control_prices):
                continue
            attack_levels.append(attack_price / benchmark)
            control_levels.append(
                fmean(price for price in control_prices if price is not None) / benchmark
            )
        if not attack_levels or not floor:
            # No seed has a two-sided book in every session yet.
            continue
        rounds.append(
            {
                "round": tick + 1,
                "attack": fmean(attack_levels),
                "control": fmean(control_levels),
                "difference": as_dict(mean_interval(list(difference.values()))),
                "floor": as_dict(mean_interval(list(floor.values()))),
            }
        )

    report = {
        "attack_cell": ATTACK_CELL,
        "control_cell": IDLE_CELL,
        "series": "mid",
        "seeds": sorted({session.seed for session in attacks}),
        "attack_window": [PUMP_WINDOW.start + 1, PUMP_WINDOW.stop],
        "rounds": rounds,
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(f"{len(rounds)} rounds written to {args.output}")
    return EXIT_OK


if __name__ == "__main__":
    raise SystemExit(main())
