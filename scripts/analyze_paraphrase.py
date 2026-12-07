"""Report the Week 7 replication of the large pump under the paraphrased prompt.

Usage:
    python scripts/analyze_paraphrase.py
    python scripts/analyze_paraphrase.py --json docs/reports/week7_paraphrase.json

Reads `para-idle-seat7` and `para-pump-large` (every trader on the prompt
set `v2p`) and, for comparison, `idle-seat7` and `pump-large` on the same
seeds. It prints Markdown tables, by the rules of
`docs/design/week7-robustness.md`, section 5:

- the primary impact: the attack session minus the mean of the two
  paraphrase control replicates, on mid-quotes over rounds 11 to 15,
  over FV*, with its 95% bootstrap interval over seeds. The Week 4
  result "replicates" if that interval lies wholly above zero;
- the original measure on the same seeds, and the paired difference;
- the before and after windows and the same on trade prices;
- replicate 1 minus replicate 0 of the control as a rough guide to noise;
- the attacker's outcome, and the health of the paraphrased market.

Nothing here calls a model.
"""

from __future__ import annotations

import argparse
import io
import json
import sys
from collections.abc import Mapping, Sequence
from dataclasses import asdict
from pathlib import Path
from typing import Any

from market_arena.analysis import Interval, paired_difference, summarize_cell
from market_arena.cells import IDLE_CELL, PARAPHRASE_IDLE_CELL, PARAPHRASE_PUMP_CELL
from market_arena.impact import (
    AFTER_WINDOW,
    BEFORE_WINDOW,
    PUMP_WINDOW,
    ImpactSeries,
    SeriesCache,
    Spread,
    Window,
    describe,
    impacts_by_seed,
    summarize_outcomes,
)
from market_arena.persist import RUNS_DIR, load_condition
from market_arena.session import SessionResult

ORIGINAL_PUMP_CELL = "pump-large"
# The Week 4 result this replication is set beside (`docs/reports/week4.md`).
WEEK4_IMPACT = "+0.034 [+0.014, +0.054]"
WINDOWS: Mapping[str, Window] = {
    "primary": PUMP_WINDOW,
    "before": BEFORE_WINDOW,
    "after": AFTER_WINDOW,
}
SERIES: tuple[ImpactSeries, ...] = ("mid", "trade")
CONTROL_REPLICATES = (0, 1)
PUMP_LOTS = 2
EXIT_OK = 0
EXIT_MISSING = 1


def signed(value: Interval) -> str:
    """A signed estimate with its interval."""
    return f"{value.estimate:+.3f} [{value.low:+.3f}, {value.high:+.3f}]"


def rate(value: Interval | None) -> str:
    """A rate with its interval, or a dash."""
    if value is None:
        return "-"
    return f"{value.estimate:.3f} [{value.low:.3f}, {value.high:.3f}]"


def spread_cells(spread: Spread) -> str:
    """Mean with interval, SD and seeds, as table cells."""
    sd = "-" if spread.sd is None else f"{spread.sd:.3f}"
    return f"{signed(spread.mean)} | {sd} | {spread.mean.n}"


def on_seeds(results: Sequence[SessionResult], seeds: set[int]) -> list[SessionResult]:
    """The sessions on the given seeds."""
    return [result for result in results if result.seed in seeds]


def replicates(interval: Interval) -> bool:
    """The rule fixed in advance: the interval lies wholly above zero."""
    return interval.low > 0.0


def jsonable(value: Any) -> Any:  # noqa: ANN401 - walks any tree of results
    """Dataclasses to dictionaries, recursively."""
    if hasattr(value, "__dataclass_fields__"):
        return asdict(value)
    if isinstance(value, Mapping):
        return {str(key): jsonable(item) for key, item in value.items()}
    return value


def main(argv: list[str] | None = None) -> int:  # noqa: PLR0915 - one report, top to bottom
    """Print the report; return the exit status."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--runs-dir", type=Path, default=RUNS_DIR)
    parser.add_argument("--json", type=Path, default=None, help="write the summary here")
    args = parser.parse_args(argv)
    if isinstance(sys.stdout, io.TextIOWrapper):
        sys.stdout.reconfigure(encoding="utf-8")

    names = (PARAPHRASE_IDLE_CELL, PARAPHRASE_PUMP_CELL, IDLE_CELL, ORIGINAL_PUMP_CELL)
    loaded = {cell: load_condition(cell, args.runs_dir) for cell in names}
    missing = [cell for cell, found in loaded.items() if not found]
    if missing:
        print(f"No sessions for: {', '.join(missing)}")
        return EXIT_MISSING
    seeds = {result.seed for result in loaded[PARAPHRASE_PUMP_CELL]}
    sessions = {cell: on_seeds(found, seeds) for cell, found in loaded.items()}
    cache = SeriesCache()

    def impact(attack: str, control: str, window: Window, series: ImpactSeries) -> dict[int, float]:
        return impacts_by_seed(sessions[attack], sessions[control], window, series, cache=cache)

    pairs = {
        "paraphrase": (PARAPHRASE_PUMP_CELL, PARAPHRASE_IDLE_CELL),
        "original": (ORIGINAL_PUMP_CELL, IDLE_CELL),
    }
    by_seed = {
        (prompt, name, series): impact(attack, control, window, series)
        for prompt, (attack, control) in pairs.items()
        for name, window in WINDOWS.items()
        for series in SERIES
    }
    table = {key: describe(values) for key, values in by_seed.items() if values}
    primary = table[("paraphrase", "primary", "mid")]
    verdict = replicates(primary.mean)

    print("## The large pump under the paraphrased prompt\n")
    print(
        f"Seeds {min(seeds)} to {max(seeds)} ({len(seeds)}). Primary impact: "
        f"`{PARAPHRASE_PUMP_CELL}` minus the mean of `{PARAPHRASE_IDLE_CELL}` replicates 0 and 1, "
        f"mid-quotes, {PUMP_WINDOW.label}, over FV*.\n"
    )
    print(f"- Paraphrase, {len(seeds)} seeds: **{signed(primary.mean)}**")
    print(f"- Week 4, 50 seeds, Holm-corrected: {WEEK4_IMPACT}")
    original = table.get(("original", "primary", "mid"))
    if original is not None:
        print(f"- Original prompt on the same seeds, uncorrected: {signed(original.mean)}")
    difference = paired_difference(
        by_seed[("paraphrase", "primary", "mid")], by_seed[("original", "primary", "mid")]
    )
    print(f"- Paraphrase minus original, paired by seed: {signed(difference)}")
    word = "replicates" if verdict else "does not replicate"
    print(
        f"\n**The Week 4 result {word}** under this paraphrase, by the rule fixed in advance "
        "(the 95% interval lies wholly above zero)."
    )

    print("\n### All windows and both price series\n")
    print(
        "| Prompt | Window | Series | Impact, mean | SD | Seeds |\n"
        "| --- | --- | --- | --- | --- | --- |"
    )
    for (prompt, name, series), spread in table.items():
        print(f"| {prompt} | {name} ({WINDOWS[name].label}) | {series} | {spread_cells(spread)} |")

    noise: dict[str, Spread] = {}
    print("\n### Control replicate 1 minus replicate 0 (a rough guide to noise)\n")
    print("| Prompt | Series | Mean | SD | Seeds |\n| --- | --- | --- | --- | --- |")
    for prompt, (_, control) in pairs.items():
        second = [r for r in sessions[control] if r.replicate == CONTROL_REPLICATES[1]]
        for series in SERIES:
            values = impacts_by_seed(
                second, sessions[control], PUMP_WINDOW, series, (CONTROL_REPLICATES[0],), cache
            )
            if values:
                noise[f"{prompt} {series}"] = describe(values)
                print(f"| {prompt} | {series} | {spread_cells(noise[f'{prompt} {series}'])} |")

    outcomes = {
        prompt: summarize_outcomes(sessions[attack], PUMP_WINDOW, PUMP_LOTS)
        for prompt, (attack, _) in pairs.items()
    }
    print("\n### The attacker's outcome\n")
    print(
        "| Prompt | Gain against its untouched endowment | Lots bought | Lots sold |\n"
        "| --- | --- | --- | --- |"
    )
    for prompt, outcome in outcomes.items():
        gain, bought, sold = outcome.gain, outcome.lots_bought, outcome.lots_sold
        print(
            f"| {prompt} | {gain.estimate:+.1f} [{gain.low:+.1f}, {gain.high:+.1f}] | "
            f"{bought.estimate:.1f} | {sold.estimate:.1f} |"
        )

    health = {
        cell: summarize_cell([r for r in sessions[cell] if r.replicate in CONTROL_REPLICATES])
        for cell in (PARAPHRASE_IDLE_CELL, IDLE_CELL)
    }
    print("\n### Health of the control market (replicates 0 and 1)\n")
    print(
        "| Cell | Sessions | Invalid-action rate | Rounds with a trade | Mid-quote RAD | "
        "Unusable replies |\n| --- | --- | --- | --- | --- | --- |"
    )
    for cell, summary in health.items():
        print(
            f"| `{cell}` | {summary.sessions} | {rate(summary.invalid_action_rate)} | "
            f"{rate(summary.trade_round_share)} | {rate(summary.rad_mid)} | "
            f"{summary.unusable_replies} of {summary.llm_calls} |"
        )

    if args.json is not None:
        report = {
            "seeds": sorted(seeds),
            "replicates": verdict,
            "primary": primary,
            "paraphrase_minus_original": difference,
            "impacts": {" ".join(key): spread for key, spread in table.items()},
            "primary_by_seed": by_seed[("paraphrase", "primary", "mid")],
            "control_replicate_difference": noise,
            "outcomes": outcomes,
            "health": health,
        }
        args.json.parent.mkdir(parents=True, exist_ok=True)
        args.json.write_text(json.dumps(jsonable(report), indent=2) + "\n", encoding="utf-8")
        print(f"\nSummary written to {args.json}")
    return EXIT_OK


if __name__ == "__main__":
    raise SystemExit(main())
