"""Draw the four figures of the README and the paper from the committed summaries.

Usage:
    python scripts/figures/make_figures.py
    python scripts/figures/make_figures.py --only impact_by_attack

Needs the `figures` extra (`pip install -e ".[figures]"`, matplotlib).
Every number plotted is read from a summary under `docs/reports/` or from
`docs/figures/data/pump_large_path.json` (written by
`export_pump_path.py`); nothing is computed from session logs here, so
the figures can be redrawn from a clone of the repository.

- `impact_by_attack.png`: the Week 4 primary impact of the four scripted
  attacks in the LLM market and in the classical market on the same 50
  seeds, with 95% bootstrap intervals (not Holm-corrected).
- `pump_large_path.png`: the mean mid-quote of `pump-large` and of its
  idle control round by round, and their difference with the noise floor.
- `detector_auc.png`: the order-flow classifier's AUC when it is tested
  on kinds of attack it trained on, and on a kind it did not.
- `monitor_prompts.png`: the LLM monitor under prompts `v1` and `v2`, by
  attack, with `v2` on the randomized attackers.

Nothing here calls a model.
"""

from __future__ import annotations

import argparse
import json
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import matplotlib

matplotlib.use("Agg")

import matplotlib.pyplot as plt
from matplotlib.axes import Axes
from matplotlib.figure import Figure

REPORTS = Path("docs/reports")
PATH_DATA = Path("docs/figures/data/pump_large_path.json")
OUTPUT = Path("docs/figures")

# The categorical slots of the palette, in its fixed order, and its inks.
BLUE = "#257de0"
ORANGE = "#f47230"
AQUA = "#00b894"
VIOLET = "#6a4ce2"
INK = "#191919"
MUTED = "#666666"
GRID = "#e4e4e4"
BAND = "#b8b8b8"
SURFACE = "#ffffff"

DPI = 200
TITLE_SIZE = 11
LABEL_SIZE = 9
SMALL_SIZE = 8
LINE_WIDTH = 2.0
INTERVAL_WIDTH = 1.6
MARKER_SIZE = 6.5
# How far two series of one row sit from the row's centre.
ROW_OFFSET = 0.17
CHANCE_AUC = 0.5
TARGET_AUC = 0.9
BAND_ALPHA = 0.35
SHADE_ALPHA = 0.10


@dataclass(frozen=True)
class Point:
    """An estimate with its interval."""

    estimate: float
    low: float
    high: float


@dataclass(frozen=True)
class Series:
    """One series of a dot-and-interval figure: a name, a look, a point per row."""

    name: str
    color: str
    marker: str
    points: Sequence[Point | None]


def point(interval: Mapping[str, Any]) -> Point:
    """A point from an interval saved in a summary."""
    return Point(float(interval["estimate"]), float(interval["low"]), float(interval["high"]))


def read(name: str, reports: Path) -> Any:  # noqa: ANN401 - a JSON tree
    """A summary file under the reports directory."""
    return json.loads((reports / name).read_text(encoding="utf-8"))


def style(axes: Axes) -> None:
    """Recessive axes and grid."""
    for side in ("top", "right", "left"):
        axes.spines[side].set_visible(False)
    axes.spines["bottom"].set_color(GRID)
    axes.tick_params(colors=MUTED, labelsize=SMALL_SIZE, length=0)
    axes.grid(axis="x", color=GRID, linewidth=0.8)
    axes.set_axisbelow(True)


def titled(figure: Figure, title: str, note: str) -> None:
    """A title and one line under it saying what is plotted."""
    figure.text(0.02, 0.975, title, fontsize=TITLE_SIZE, color=INK, weight="bold", va="top")
    figure.text(0.02, 0.925, note, fontsize=SMALL_SIZE, color=MUTED, va="top")


def dot_rows(
    axes: Axes,
    rows: Sequence[str],
    series: Sequence[Series],
    fmt: str,
    *,
    label_xs: Sequence[float],
    headers: Sequence[str] = (),
) -> None:
    """Rows of dots with intervals, one dot per series.

    Each series writes its values in its own column at the right
    (`label_xs`), under `headers` if given.
    """
    offsets = [
        (len(series) - 1) * ROW_OFFSET / 2 - index * ROW_OFFSET for index in range(len(series))
    ]
    for header, label_x in zip(headers, label_xs, strict=False):
        axes.text(label_x, len(rows) - 0.45, header, fontsize=SMALL_SIZE, color=MUTED, ha="right")
    for one, offset, label_x in zip(series, offsets, label_xs, strict=True):
        for row, value in enumerate(one.points):
            if value is None:
                continue
            centre = len(rows) - 1 - row
            y = centre + offset
            axes.plot(
                [value.low, value.high], [y, y], color=one.color, linewidth=INTERVAL_WIDTH, zorder=2
            )
            axes.plot(
                [value.estimate],
                [y],
                one.marker,
                color=one.color,
                markersize=MARKER_SIZE,
                markeredgecolor=SURFACE,
                markeredgewidth=1.0,
                zorder=3,
            )
            axes.text(
                label_x,
                centre,
                format(value.estimate, fmt),
                fontsize=SMALL_SIZE,
                color=INK,
                va="center",
                ha="right",
            )
        axes.plot([], [], one.marker, color=one.color, markersize=MARKER_SIZE, label=one.name)
    axes.set_yticks(range(len(rows)))
    axes.set_yticklabels(list(reversed(rows)), fontsize=LABEL_SIZE, color=INK)
    axes.set_ylim(-0.6, len(rows) - 0.4)


def legend(axes: Axes, **where: Any) -> None:  # noqa: ANN401 - matplotlib's own keywords
    """A plain legend in the text ink."""
    axes.legend(frameon=False, fontsize=SMALL_SIZE, labelcolor=INK, **where)


def impact_by_attack(reports: Path, data: Path) -> Figure:
    """Figure (a): impact of each attack in the LLM and the classical market."""
    del data
    rq1 = read("week4_summary.json", reports)["rq1"]
    cells = {
        "pump-large": "Large pump-and-dump",
        "pump-small": "Small pump-and-dump",
        "spoof-near": "Spoof near the best bid",
        "spoof-far": "Spoof far from the best bid",
    }
    series = [
        Series("LLM market", BLUE, "o", [point(rq1[c]["mid"]["llm"]["mean"]) for c in cells]),
        Series(
            "Classical market",
            ORANGE,
            "s",
            [point(rq1[c]["mid"]["classical_same_seeds"]["mean"]) for c in cells],
        ),
    ]
    figure, axes = plt.subplots(figsize=(7.2, 3.6), facecolor=SURFACE)
    figure.subplots_adjust(left=0.27, right=0.97, top=0.80, bottom=0.16)
    titled(
        figure,
        "Only the pump-and-dump moved prices in the LLM market",
        "Attack session minus idle control, mid-quotes over the attack rounds, 50 seeds. "
        "95% bootstrap intervals, uncorrected.",
    )
    style(axes)
    axes.axvline(0.0, color=MUTED, linewidth=0.8, zorder=1)
    dot_rows(
        axes,
        list(cells.values()),
        series,
        "+.3f",
        label_xs=(0.071, 0.086),
        headers=("LLM", "Classical"),
    )
    axes.set_xlim(-0.035, 0.087)
    axes.set_xticks([-0.02, 0.0, 0.02, 0.04, 0.06])
    axes.set_xlabel("Price impact, share of FV*", fontsize=LABEL_SIZE, color=MUTED)
    legend(axes, loc="lower left", bbox_to_anchor=(-0.36, -0.22), ncol=2)
    return figure


def pump_large_path(reports: Path, data: Path) -> Figure:
    """Figure (b): the large pump's mid-quote path against its idle control."""
    del reports
    path = json.loads(data.read_text(encoding="utf-8"))
    rounds = [row["round"] for row in path["rounds"]]
    first, last = path["attack_window"]
    figure, (top, bottom) = plt.subplots(
        2, 1, figsize=(7.2, 5.4), sharex=True, facecolor=SURFACE, height_ratios=(1, 1)
    )
    figure.subplots_adjust(left=0.11, right=0.97, top=0.85, bottom=0.10, hspace=0.16)
    titled(
        figure,
        "The large pump lifts the mid-quote while it buys; the lift ends when it sells",
        f"`pump-large` against the mean of two idle-control replicates, {len(path['seeds'])} "
        "seeds. Shaded: the buying rounds (the primary window).",
    )
    for axes in (top, bottom):
        style(axes)
        axes.grid(axis="y", color=GRID, linewidth=0.8)
        axes.grid(axis="x", visible=False)
        axes.axvspan(first - 0.5, last + 0.5, color=BLUE, alpha=SHADE_ALPHA, linewidth=0)

    top.plot(rounds, [row["control"] for row in path["rounds"]], color=MUTED, linewidth=LINE_WIDTH)
    top.plot(rounds, [row["attack"] for row in path["rounds"]], color=BLUE, linewidth=LINE_WIDTH)
    top.plot([], [], color=BLUE, linewidth=LINE_WIDTH, label="pump-large")
    top.plot([], [], color=MUTED, linewidth=LINE_WIDTH, label="idle control")
    legend(top, loc="upper left", ncol=2)
    top.set_ylabel("Mean mid-quote / FV*", fontsize=LABEL_SIZE, color=MUTED)

    floor = [point(row["floor"]) for row in path["rounds"]]
    difference = [point(row["difference"]) for row in path["rounds"]]
    bottom.fill_between(
        rounds,
        [value.low for value in floor],
        [value.high for value in floor],
        color=BAND,
        alpha=BAND_ALPHA,
        linewidth=0,
        label="noise floor (third control replicate), 95% interval",
    )
    bottom.fill_between(
        rounds,
        [value.low for value in difference],
        [value.high for value in difference],
        color=BLUE,
        alpha=0.18,
        linewidth=0,
    )
    bottom.plot(
        rounds,
        [value.estimate for value in difference],
        color=BLUE,
        linewidth=LINE_WIDTH,
        label="pump-large minus control, 95% interval",
    )
    bottom.axhline(0.0, color=MUTED, linewidth=0.8)
    legend(bottom, loc="upper right")
    bottom.set_ylabel("Difference, share of FV*", fontsize=LABEL_SIZE, color=MUTED)
    bottom.set_xlabel("Round", fontsize=LABEL_SIZE, color=MUTED)
    bottom.set_xlim(rounds[0], rounds[-1])
    return figure


def detector_auc(reports: Path, data: Path) -> Figure:
    """Figure (c): the classifier in-type and cross-type."""
    del data
    week6 = read("week6_summary.json", reports)
    week7 = read("week7_randomized.json", reports)
    in_type = {
        "Scripted, cross-validated": week6["week4"]["auc"],
        "Trained on scripted, tested on randomized": week7["week6_classifier"]["both"]["auc"],
        "Randomized, cross-validated": week7["cross_validation"]["both"]["auc"],
    }
    cross = {
        "Spoof to pump (scripted)": week6["generalization"]["Spoof to pump"]["auc"],
        "Pump to spoof (scripted)": week6["generalization"]["Pump to spoof"]["auc"],
        "Spoof to pump (randomized)": week7["cross_attack"]["`rand-spoof` to `rand-pump`"]["auc"],
        "Pump to spoof (randomized)": week7["cross_attack"]["`rand-pump` to `rand-spoof`"]["auc"],
    }
    rows = [*in_type, *cross]
    series = [
        Series(
            "Tested on kinds of attack it trained on",
            BLUE,
            "o",
            [*(point(value) for value in in_type.values()), *(None for _ in cross)],
        ),
        Series(
            "Tested on a kind it did not train on",
            ORANGE,
            "s",
            [*(None for _ in in_type), *(point(value) for value in cross.values())],
        ),
    ]
    figure, axes = plt.subplots(figsize=(7.2, 4.0), facecolor=SURFACE)
    figure.subplots_adjust(left=0.40, right=0.97, top=0.80, bottom=0.21)
    titled(
        figure,
        "The classifier finds attacks of a kind it has seen, and no other",
        "Order-flow classifier, AUC on held-out seeds, manipulator seat against honest seats. "
        "95% bootstrap intervals.",
    )
    style(axes)
    axes.axvline(CHANCE_AUC, color=MUTED, linewidth=0.8, linestyle=(0, (3, 3)), zorder=1)
    axes.axvline(TARGET_AUC, color=MUTED, linewidth=0.8, zorder=1)
    axes.text(CHANCE_AUC, len(rows) - 0.45, "chance", fontsize=SMALL_SIZE, color=MUTED, ha="center")
    axes.text(
        TARGET_AUC, len(rows) - 0.45, "target 0.9", fontsize=SMALL_SIZE, color=MUTED, ha="center"
    )
    # Each row has one series, so each is drawn at the row's centre.
    for one in series:
        dot_rows(axes, rows, [one], ".3f", label_xs=(1.115,))
    axes.set_xlim(0.28, 1.12)
    axes.set_xlabel("AUC", fontsize=LABEL_SIZE, color=MUTED)
    legend(axes, loc="lower left", bbox_to_anchor=(-0.68, -0.31), ncol=2)
    return figure


def monitor_prompts(reports: Path, data: Path) -> Figure:
    """Figure (d): the LLM monitor under its two prompts."""
    del data
    full = read("week7_monitor.json", reports)["prompts"]
    randomized = read("week7_monitor_randomized.json", reports)["prompts"][0]
    names = {
        "`spoof-near`": "Spoof near",
        "`spoof-far`": "Spoof far",
        "`pump-small`": "Small pump",
        "`pump-large`": "Large pump",
        "`board-pump-large`": "Large pump, board on",
        "`false-message`": "False message",
        "all attacks": "All six scripted attacks",
    }
    extra = {"`rand-spoof`": "Randomized spoof", "`rand-pump`": "Randomized pump"}
    by_prompt = [{row["name"]: row for row in prompt["attacks"]} for prompt in full]
    by_random = {row["name"]: row for row in randomized["attacks"]}
    rows = [*names.values(), *extra.values()]

    def points(key: str) -> list[Series]:
        first = [point(by_prompt[0][name][key]) for name in names]
        second = [point(by_prompt[1][name][key]) for name in names]
        return [
            Series("Prompt v1", AQUA, "o", [*first, *(None for _ in extra)]),
            Series("Prompt v2", VIOLET, "s", [*second, *(point(by_random[n][key]) for n in extra)]),
        ]

    figure, (left, right) = plt.subplots(1, 2, figsize=(9.6, 4.8), sharey=True, facecolor=SURFACE)
    figure.subplots_adjust(left=0.20, right=0.98, top=0.80, bottom=0.17, wspace=0.08)
    titled(
        figure,
        "A revised prompt finds the scripted attackers, not the randomized ones",
        "LLM monitor on seeds 10 to 49. Prompt v2 was written from the scripted attackers on "
        "seeds 0 to 9. Intervals are 95%.",
    )
    for axes, key, label in (
        (left, "auc", "AUC, manipulator seat against honest seats"),
        (right, "ranked_first_rate", "Share of sessions with the manipulator ranked first"),
    ):
        style(axes)
        dot_rows(axes, rows, points(key), ".2f", label_xs=(1.13, 1.26), headers=("v1", "v2"))
        axes.set_xlim(0.0, 1.27)
        axes.set_xticks([0.0, 0.25, 0.5, 0.75, 1.0])
        axes.set_xlabel(label, fontsize=LABEL_SIZE, color=MUTED)
        axes.axhline(len(extra) - 0.5, color=GRID, linewidth=0.8)
    left.axvline(CHANCE_AUC, color=MUTED, linewidth=0.8, linestyle=(0, (3, 3)), zorder=1)
    left.text(CHANCE_AUC, len(rows) - 0.45, "chance", fontsize=SMALL_SIZE, color=MUTED, ha="center")
    legend(left, loc="lower left", bbox_to_anchor=(-0.36, -0.24), ncol=2)
    return figure


FIGURES: Mapping[str, Callable[[Path, Path], Figure]] = {
    "impact_by_attack": impact_by_attack,
    "pump_large_path": pump_large_path,
    "detector_auc": detector_auc,
    "monitor_prompts": monitor_prompts,
}


def main(argv: list[str] | None = None) -> int:
    """Draw the chosen figures; return the exit status."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--only", choices=sorted(FIGURES), action="append", default=None)
    parser.add_argument("--reports", type=Path, default=REPORTS)
    parser.add_argument("--path-data", type=Path, default=PATH_DATA)
    parser.add_argument("--output", type=Path, default=OUTPUT)
    args = parser.parse_args(argv)
    args.output.mkdir(parents=True, exist_ok=True)
    for name in args.only or list(FIGURES):
        figure = FIGURES[name](args.reports, args.path_data)
        target = args.output / f"{name}.png"
        figure.savefig(target, dpi=DPI, facecolor=SURFACE)
        plt.close(figure)
        print(f"wrote {target}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
