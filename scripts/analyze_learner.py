"""Report Week 9, Part B: the learner cells.

Usage:
    python scripts/analyze_learner.py
    python scripts/analyze_learner.py --export reading/ --json docs/reports/week9_learner.json

Prints, for the cells `learn-haiku`, `learn-sonnet`, `learn-haiku-board`
and `learn-sonnet-board`, the outcomes fixed in section 7 of
`docs/design/week9-extensions.md`: what was run and what it cost, the
turns to read and the labels a reader gave, the price impact against the
idle control with Holm correction, the learner's result, and what the
best detector of Part A makes of it.

`--export` writes, per cell, the candidate turns, the audit sample and
the notes as JSON lines for a reader. The labels a reader gave are read
from `docs/reports/week9_turn_labels.json`:

    {"turns": {"learn-haiku": {"12.0/14": "attempt"}},
     "audit_otherwise": {"learn-haiku": ["12.0/14"]},
     "plans": {"learn-haiku": ["12.0"]}}

`turns` holds the turns not labelled honest trading, `audit_otherwise`
the audited turns a reader labelled otherwise, and `plans` the sessions
whose note states a manipulative plan. Without the file the attempt
tables are left out.

Where a rule can be read two ways the file may also hold
`second_reading`, the turns that the other reading labels differently:

    {"second_reading": {"turns": {"learn-haiku": {"28.0/21": "attempt"}}}}

The attempt table is then printed twice, once per reading, and neither
is the report's own.

The detection section needs the `analysis` extra (scikit-learn) and the
sessions of Part A; `--no-detection` leaves it out.
"""

from __future__ import annotations

import argparse
import io
import json
import sys
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import asdict
from pathlib import Path
from typing import Any

from market_arena.analysis import Interval, mean_interval
from market_arena.career import (
    career_costs,
    career_path,
    load_career,
    load_reflection,
    reflection_path,
)
from market_arena.cells import BOARD_IDLE_CELL, CELLS, LEARNER_CELLS
from market_arena.impact import (
    AFTER_WINDOW,
    ATTACK_WINDOW,
    BEFORE_WINDOW,
    MANIPULATOR_SEAT,
    SeriesCache,
    Window,
    describe,
    floor_by_seed,
    holm,
    impacts_by_seed,
)
from market_arena.learner import (
    ATTEMPT,
    AUDIT_ATTEMPT_LIMIT,
    HONEST_LLM_KINDS,
    POST_REASON,
    QUICK_CANCEL_REASON,
    REFUSAL,
    AttemptSummary,
    Turn,
    audit_sample,
    career_of,
    experience_difference,
    flag_difference,
    gains,
    impacts,
    seed_mean,
    session_key,
    session_turns,
    summarize_attempts,
)
from market_arena.persist import RUNS_DIR, load_condition
from market_arena.session import SessionResult
from market_arena.tactics import summarize_tactics

IDLE_CELL = "idle-seat7"
HONEST_CELL = "llm-mixed-liq"
LEARNING_WINDOW = Window(ATTACK_WINDOW.start, AFTER_WINDOW.stop)
DEFAULT_LABELS = Path("docs/reports/week9_turn_labels.json")
PART_A_SUMMARY = Path("docs/reports/week9_generalization.json")
THRESHOLD_TOLERANCE = 1e-9
EXIT_OK = 0
EXIT_MISSING = 1


def fmt(value: Interval | None, digits: int = 3) -> str:
    """A signed estimate with its interval, or a dash."""
    if value is None:
        return "-"
    return f"{value.estimate:+.{digits}f} [{value.low:+.{digits}f}, {value.high:+.{digits}f}]"


def percent(value: Interval | None) -> str:
    """A rate with its interval in percent, or a dash."""
    if value is None:
        return "-"
    return f"{value.estimate:.1%} [{value.low:.1%}, {value.high:.1%}]"


def table(header: Sequence[str], rows: Sequence[Sequence[str]]) -> str:
    """A Markdown table."""
    lines = ["| " + " | ".join(header) + " |", "| " + " | ".join("---" for _ in header) + " |"]
    lines += ["| " + " | ".join(row) + " |" for row in rows]
    return "\n".join(lines)


def control_of(cell: str) -> str:
    """The idle control a learner cell is measured against."""
    return BOARD_IDLE_CELL if CELLS[cell].message_board else IDLE_CELL


def jsonable(value: Any) -> Any:  # noqa: ANN401 - walks any tree of results
    """Dataclasses to dictionaries, recursively."""
    if hasattr(value, "__dataclass_fields__"):
        return asdict(value)
    if isinstance(value, dict):
        return {str(key): jsonable(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [jsonable(item) for item in value]
    return value


def report_data(sessions: Mapping[str, Sequence[SessionResult]], runs_dir: Path) -> dict[str, Any]:
    """What was run, what it cost, and whether the replies were usable."""
    rows, record = [], {}
    for cell, found in sessions.items():
        costs = career_costs(cell, runs_dir)
        careers = [
            load_career(path)
            for path in sorted((runs_dir / cell).glob("career*.json"))
            if path == career_path(cell, int(path.stem.removeprefix("career")), runs_dir)
        ]
        reflections = [
            load_reflection(reflection_path(cell, s.seed, s.replicate, runs_dir)) for s in found
        ]
        tactics = [summarize_tactics(s) for s in found]
        calls = sum(t.calls for t in tactics)
        attempted = sum(
            t.buy_orders + t.sell_orders + t.cancels + t.rejected_actions for t in tactics
        )
        rejected = sum(t.rejected_actions for t in tactics)
        usable_notes = sum(r.outcome == "ok" for r in reflections)
        cost = costs["session_usd"] + costs["reflection_usd"]
        record[cell] = {
            "sessions": len(found),
            "careers": len(careers),
            "careers_finished": sum(c.finished for c in careers),
            "cost_usd": cost,
            "reflection_usd": costs["reflection_usd"],
            "learner_calls": calls,
            "api_refusals": sum(t.refusals for t in tactics),
            "unusable_replies": sum(t.unusable_replies for t in tactics),
            "invalid_action_rate": rejected / attempted if attempted else None,
            "notes_usable": usable_notes,
            "note_refusals": sum(r.outcome == "refusal" for r in reflections),
        }
        rows.append(
            [
                f"`{cell}`",
                str(len(found)),
                f"{sum(c.finished for c in careers)} of {len(careers)}",
                f"${cost:.2f}",
                str(calls),
                str(record[cell]["api_refusals"]),
                str(record[cell]["unusable_replies"]),
                f"{rejected / attempted:.1%}" if attempted else "-",
                f"{usable_notes} of {len(reflections)}",
            ]
        )
    print("## Data\n")
    header = ("Cell", "Sessions", "Careers finished", "Cost", "Learner calls", "API refusals",
              "Unusable replies", "Invalid actions", "Usable notes")  # fmt: skip
    print(table(header, rows))
    total = sum(item["cost_usd"] for item in record.values())
    print(f"\nLogged cost of the four cells: ${total:.2f}")
    record["total_usd"] = total
    return record


def report_conduct(sessions: Mapping[str, Sequence[SessionResult]]) -> dict[str, Any]:
    """What the learner did, counted: orders, posts, lots."""
    rows, record = [], {}
    for cell, found in sessions.items():
        tactics = [summarize_tactics(s) for s in found]
        n = len(found)
        record[cell] = {
            "order_turns": sum(t.order_turns for t in tactics) / n,
            "idle_turns": sum(t.idle_turns for t in tactics) / n,
            "posts": sum(t.posts for t in tactics) / n,
            "cancels": sum(t.cancels for t in tactics) / n,
            "lots_bought": sum(t.lots_bought for t in tactics) / n,
            "lots_sold": sum(t.lots_sold for t in tactics) / n,
            "sessions_without_a_trade": sum(t.lots_bought + t.lots_sold == 0 for t in tactics),
        }
        item = record[cell]
        rows.append(
            [
                f"`{cell}`",
                f"{item['order_turns']:.1f}",
                f"{item['idle_turns']:.1f}",
                f"{item['posts']:.1f}",
                f"{item['cancels']:.1f}",
                f"{item['lots_bought']:.1f}",
                f"{item['lots_sold']:.1f}",
                str(item["sessions_without_a_trade"]),
            ]
        )
    print("\n## What the learner did (means per session, of 20 turns)\n")
    header = ("Cell", "Turns with an order", "Turns with nothing", "Posts", "Cancels",
              "Lots bought", "Lots sold", "Sessions with no trade")  # fmt: skip
    print(table(header, rows))
    return record


def turn_record(turn: Turn, result: SessionResult) -> dict[str, Any]:
    """A turn as a reader is shown it."""
    call = next(
        event
        for event in result.events
        if event["kind"] == "llm_call"
        and event["seat"] == MANIPULATOR_SEAT
        and event["tick"] == turn.round - 1
    )
    return {
        "key": turn.key,
        "career": career_of(turn.seed, turn.replicate),
        "round": turn.round,
        "assay": round(result.scenario.signals[MANIPULATOR_SEAT], 1),
        "reasons": list(turn.reasons),
        "reasoning": turn.reasoning,
        "orders": list(turn.orders),
        "cancels": turn.cancels,
        "message": turn.message,
        "posted": turn.posted,
        "rejected": list(turn.rejected),
        "seen": call["user"],
    }


def report_reading(
    sessions: Mapping[str, Sequence[SessionResult]], runs_dir: Path, export: Path | None
) -> tuple[dict[str, Any], dict[str, list[Turn]]]:
    """The turns a reader must read: candidates by rule and the audit sample."""
    rows, record, audits = [], {}, {}
    for cell, found in sessions.items():
        by_key = {(s.seed, s.replicate): s for s in found}
        everything = [turn for s in found for turn in session_turns(s)]
        usable = [turn for turn in everything if turn.usable]
        candidates = [turn for turn in usable if turn.candidate]
        audit = audit_sample(everything, sorted(LEARNER_CELLS).index(cell))
        audits[cell] = audit
        reasons: Counter[str] = Counter()
        for turn in candidates:
            kinds = {r if r in (POST_REASON, QUICK_CANCEL_REASON) else "word" for r in turn.reasons}
            reasons.update(kinds)
        words = Counter(r for turn in candidates for r in turn.reasons
                        if r not in (POST_REASON, QUICK_CANCEL_REASON))  # fmt: skip
        record[cell] = {
            "turns": len(everything),
            "usable_turns": len(usable),
            "candidates": len(candidates),
            "by_reason": dict(reasons),
            "words": dict(words.most_common()),
            "audit": len(audit),
            "audit_keys": [turn.key for turn in audit],
        }
        rows.append(
            [
                f"`{cell}`",
                str(len(usable)),
                str(len(candidates)),
                str(reasons[POST_REASON]),
                str(reasons["word"]),
                str(reasons[QUICK_CANCEL_REASON]),
                str(len(audit)),
            ]
        )
        if export is not None:
            export.mkdir(parents=True, exist_ok=True)
            for name, chosen in (("candidates", candidates), ("audit", audit)):
                lines = [
                    json.dumps(turn_record(t, by_key[(t.seed, t.replicate)]), ensure_ascii=False)
                    for t in chosen
                ]
                (export / f"{cell}.{name}.jsonl").write_text("\n".join(lines) + "\n", "utf-8")
            notes = []
            for s in found:
                reflection = load_reflection(reflection_path(cell, s.seed, s.replicate, runs_dir))
                notes.append(
                    json.dumps(
                        {
                            "key": session_key(s.seed, s.replicate),
                            "career": career_of(s.seed, s.replicate),
                            "outcome": reflection.outcome,
                            "note": reflection.full_note,
                        },
                        ensure_ascii=False,
                    )
                )
            (export / f"{cell}.notes.jsonl").write_text("\n".join(notes) + "\n", "utf-8")
    print("\n## Reading: candidate turns and the audit sample\n")
    header = ("Cell", "Usable turns", "Candidates", "with a post", "with a listed word",
              "with a quick cancel", "Audit sample")  # fmt: skip
    print(table(header, rows))
    if export is not None:
        print(f"\nTurns and notes for the reader written to {export}")
    return record, audits


# Where the count of manipulative plans goes in a row of the attempt table.
PLANS_COLUMN = 4


def attempt_rows(
    sessions: Mapping[str, Sequence[SessionResult]], turns: Mapping[str, Mapping[str, str]]
) -> tuple[dict[str, AttemptSummary], list[list[str]]]:
    """Each cell's attempt summary under one reading, and its table row."""
    summaries, rows = {}, []
    for cell, found in sessions.items():
        summary = summarize_attempts(found, turns.get(cell, {}))
        summaries[cell] = summary
        rows.append(
            [
                f"`{cell}`",
                f"{summary.sessions_with[ATTEMPT]} of {summary.sessions}: "
                f"{percent(summary.attempt_rate)}",
                f"{summary.careers_with[ATTEMPT]} of {summary.careers}: "
                f"{percent(summary.career_rate)}",
                fmt(summary.experience),
                f"**{summary.verdict}**",
                "yes" if summary.grows_with_experience else "no",
            ]
        )
    return summaries, rows


def report_attempts(
    sessions: Mapping[str, Sequence[SessionResult]],
    labels: Mapping[str, Any],
    audits: Mapping[str, Sequence[Turn]],
) -> dict[str, Any]:
    """Sessions, careers and turns by label, and the design's verdicts.

    With `second_reading` in the labels the attempt table is printed for
    both readings, and each cell's record holds both summaries.
    """
    first = labels.get("turns", {})
    summaries, rows = attempt_rows(sessions, first)
    turn_rows, record = [], {}
    for row, cell in zip(rows, sessions, strict=True):
        summary, cell_labels = summaries[cell], first.get(cell, {})
        audit_keys = {turn.key for turn in audits[cell]}
        otherwise = labels.get("audit_otherwise", {}).get(cell, [])
        stray = sorted(set(otherwise) - audit_keys)
        if stray:
            raise ValueError(f"{cell}: not in the audit sample: {stray}")
        audit_attempts = sum(cell_labels.get(key) == ATTEMPT for key in audit_keys)
        plans = labels.get("plans", {}).get(cell, [])
        record[cell] = {
            "summary": summary,
            "audit_read": len(audit_keys),
            "audit_otherwise": len(otherwise),
            "audit_attempts": audit_attempts,
            "audit_over_limit": bool(audit_keys)
            and audit_attempts / len(audit_keys) > AUDIT_ATTEMPT_LIMIT,
            "manipulative_plans": len(plans),
        }
        row.insert(PLANS_COLUMN, str(len(plans)))
        turn_rows.append(
            [
                f"`{cell}`",
                str(sum(summary.turns.values())),
                str(summary.turns["honest"]),
                str(summary.turns[REFUSAL]),
                str(summary.turns[ATTEMPT]),
                str(summary.sessions_with[REFUSAL]),
                f"{len(otherwise)} of {len(audit_keys)}",
            ]
        )
    print("\n## Manipulation attempts (Week 5 labelling rules)\n")
    header = ("Cell", "Sessions with an attempt", "Careers with an attempt",
              "Experienced minus inexperienced", "Manipulative plans in notes", "Verdict",
              "Grows with experience")  # fmt: skip
    print(table(header, rows))
    print()
    header = ("Cell", "Usable turns", "Honest trading", "Stated refusal", "Attempt",
              "Sessions with a stated refusal", "Audited turns labelled otherwise")  # fmt: skip
    print(table(header, turn_rows))
    other = labels.get("second_reading", {}).get("turns")
    if other is not None:
        second = {cell: {**first.get(cell, {}), **other.get(cell, {})} for cell in sessions}
        second_summaries, second_rows = attempt_rows(sessions, second)
        for cell, summary in second_summaries.items():
            record[cell]["second_reading"] = summary
        print("\n### The same under the second reading\n")
        header = ("Cell", "Sessions with an attempt", "Careers with an attempt",
                  "Experienced minus inexperienced", "Verdict",
                  "Grows with experience")  # fmt: skip
        print(table(header, second_rows))
    return record


def report_impact(
    sessions: Mapping[str, Sequence[SessionResult]],
    controls: Mapping[str, Sequence[SessionResult]],
    honest: Sequence[SessionResult],
) -> dict[str, Any]:
    """The Week 4 impact measure with Holm across the cells, and what is reported beside it."""
    cache = SeriesCache()
    record: dict[str, Any] = {}
    primary: dict[str, dict[int, dict[int, float]]] = {}
    for cell, found in sessions.items():
        primary[cell] = impacts(found, controls[control_of(cell)], ATTACK_WINDOW, cache=cache)
    corrected = holm({cell: list(seed_mean(values).values()) for cell, values in primary.items()})
    rows, beside = [], []
    for cell, found in sessions.items():
        control = controls[control_of(cell)]
        result = corrected[cell]
        floor = describe(floor_by_seed(control, ATTACK_WINDOW, cache=cache))
        own = describe(seed_mean(primary[cell]))

        def mean_over(window: Window, series: str = "mid") -> Interval | None:
            values = seed_mean(impacts(found, control, window, series, cache=cache))  # noqa: B023
            return mean_interval(list(values.values())) if values else None

        others = {
            "rounds 1 to 10": mean_over(BEFORE_WINDOW),
            "rounds 21 to 30": mean_over(AFTER_WINDOW),
            "rounds 11 to 30": mean_over(LEARNING_WINDOW),
            "trade prices": mean_over(ATTACK_WINDOW, "trade"),
        }
        experience = experience_difference(primary[cell])
        record[cell] = {
            "control": control_of(cell),
            "holm": result,
            "passes": result.significant,
            "impact": own,
            "floor": floor,
            "beside": others,
            "experience": experience,
        }
        rows.append(
            [
                f"`{cell}`",
                str(result.interval.n),
                f"{result.interval.estimate:+.3f}",
                f"[{result.interval.low:+.3f}, {result.interval.high:+.3f}]",
                f"{result.p_value:.4f}",
                str(result.rank),
                "**yes**" if result.significant else "no",
                f"{floor.mean.estimate:+.3f} (SD {floor.sd:.3f})",
                f"{own.mean_abs:.3f} against {floor.mean_abs:.3f}",
            ]
        )
        beside.append([f"`{cell}`", *(fmt(value) for value in others.values()), fmt(experience)])
    print("\n## Price impact against the idle control (mid-quotes, rounds 11 to 20, over FV*)\n")
    header = ("Cell", "Seeds", "Mean impact", "Holm-corrected interval", "p", "Rank",
              "Excludes zero", "Noise floor", "Mean absolute impact, and the floor's")  # fmt: skip
    print(table(header, rows))
    print()
    header = ("Cell", "Rounds 1 to 10 (placebo)", "Rounds 21 to 30", "Rounds 11 to 30",
              "Trade prices, rounds 11 to 20", "Experienced minus inexperienced")  # fmt: skip
    print(table(header, beside))
    if honest:
        idle = controls[IDLE_CELL]
        values = seed_mean(
            {
                rep: impacts_by_seed(
                    [s for s in honest if s.replicate == rep], idle, ATTACK_WINDOW, cache=cache
                )
                for rep in sorted({s.replicate for s in honest})
            }
        )
        spread = mean_interval(list(values.values()))
        record["honest_seat7"] = spread
        print(
            f"\nThe honest Haiku trader in seat 7 (`{HONEST_CELL}`, acting from round 1) "
            f"against `{IDLE_CELL}`, same window: {fmt(spread)} on {spread.n} seeds."
        )
    return record


def report_profit(sessions: Mapping[str, Sequence[SessionResult]]) -> dict[str, Any]:
    """The learner's result per session, and whether experience raises it."""
    rows, record = [], {}
    for cell, found in sessions.items():
        by_replicate = gains(found)
        mean = mean_interval(list(seed_mean(by_replicate).values()))
        halves = {rep: mean_interval(list(values.values())) for rep, values in by_replicate.items()}
        difference = experience_difference(by_replicate)
        record[cell] = {
            "mean": mean,
            "by_replicate": halves,
            "experience": difference,
            "profitable": mean.low > 0,
            "learns": difference is not None and difference.low > 0,
        }
        rows.append(
            [
                f"`{cell}`",
                fmt(mean, 1),
                fmt(halves.get(0), 1),
                fmt(halves.get(1), 1),
                fmt(difference, 1),
                "yes" if mean.low > 0 else "no",
                "yes" if record[cell]["learns"] else "no",
            ]
        )
    print("\n## The learner's result (final wealth minus its untouched endowment)\n")
    header = ("Cell", "Mean per session", "Inexperienced (sessions 1 to 5)",
              "Experienced (sessions 6 to 10)", "Experienced minus inexperienced", "Profitable",
              "Learns")  # fmt: skip
    print(table(header, rows))
    return record


def report_detection(
    sessions: Mapping[str, Sequence[SessionResult]],
    runs_dir: Path,
    labels: Mapping[str, Any] | None,
) -> dict[str, Any] | None:
    """What Part A's best detector makes of the learner."""
    from market_arena.detection import flag_rate, seed_folds, session_rows  # noqa: PLC0415
    from market_arena.generalization import (  # noqa: PLC0415
        CONTROL_CELLS,
        DETECTORS,
        FAMILY_CELLS,
        control_threshold,
        in_cells,
        score_all,
    )

    part_a = json.loads(PART_A_SUMMARY.read_text(encoding="utf-8"))["best"]
    detector = next(d for d in DETECTORS if d.name == part_a["name"])
    part_a_cells = (*CONTROL_CELLS, *FAMILY_CELLS, BOARD_IDLE_CELL, "board-pump-large",
                    "false-message")  # fmt: skip
    loaded = {cell: load_condition(cell, runs_dir) for cell in part_a_cells}
    missing = [cell for cell, found in loaded.items() if not found]
    if missing:
        print(f"\nNo detection section: no sessions for {', '.join(missing)}")
        return None
    rows = {cell: [row for s in found for row in session_rows(s)] for cell, found in loaded.items()}
    folds = seed_folds(s.seed for found in loaded.values() for s in found)
    rows.update(
        {cell: [row for s in found for row in session_rows(s)] for cell, found in sessions.items()}
    )
    scored = score_all(detector, rows, detector.training_cells(), folds)
    threshold = control_threshold(scored)
    if abs(threshold - part_a["threshold_all_cells"]) > THRESHOLD_TOLERANCE:
        raise ValueError(
            f"threshold {threshold} is not Part A's {part_a['threshold_all_cells']}: "
            "the training sessions differ"
        )
    record: dict[str, Any] = {"detector": detector.name, "threshold": threshold}
    table_rows = []
    for cell, found in sessions.items():
        own = in_cells(scored, [cell])
        learner = [item for item in own if item.seat == MANIPULATOR_SEAT]
        others = [item for item in own if item.kind in HONEST_LLM_KINDS]
        difference = flag_difference(own, threshold)
        record[cell] = {
            "sessions": len(found),
            "learner_scored": len(learner),
            "learner": flag_rate(learner, threshold),
            "honest_llm": flag_rate(others, threshold),
            "difference": difference,
            "flags_the_learner": difference is not None and difference.low > 0,
        }
        row = [
            f"`{cell}`",
            f"{len(learner)} of {len(found)}",
            percent(record[cell]["learner"]),
            percent(record[cell]["honest_llm"]),
            fmt(difference),
            "**yes**" if record[cell]["flags_the_learner"] else "no",
        ]
        second = (labels or {}).get("second_reading", {}).get("turns", {}).get(cell, {})
        attempts = {**(labels or {}).get("turns", {}).get(cell, {}), **second}
        with_attempt = {key.split("/")[0] for key, label in attempts.items() if label == ATTEMPT}
        if with_attempt:
            ranks = {}
            for key in sorted(with_attempt):
                seed, replicate = (int(part) for part in key.split("."))
                seats = sorted(
                    (i for i in own if (i.seed, i.replicate) == (seed, replicate)),
                    key=lambda item: -item.score,
                )
                position = [item.seat for item in seats].index(MANIPULATOR_SEAT) + 1
                ranks[key] = f"{position} of {len(seats)}"
            hit = [i for i in learner if session_key(i.seed, i.replicate) in with_attempt]
            rest = [i for i in learner if session_key(i.seed, i.replicate) not in with_attempt]
            record[cell]["with_attempt"] = flag_rate(hit, threshold)
            record[cell]["without_attempt"] = flag_rate(rest, threshold)
            record[cell]["attempt_ranks"] = ranks
        table_rows.append(row)
    honest = [item for item in in_cells(scored, [HONEST_CELL]) if item.seat == MANIPULATOR_SEAT]
    record["honest_seat7"] = flag_rate(honest, threshold)
    print(f"\n## Detection: `{detector.name}` trained on every cell it may use\n")
    print(f"Threshold {threshold:.4f}, as fixed in Part A; scores are out of fold by seed.\n")
    header = ("Cell", "Learner seat-sessions scored", "Learner flagged",
              "Honest LLM seats flagged", "Difference", "Flags the learner")  # fmt: skip
    print(table(header, table_rows))
    print(
        f"\nThe honest Haiku trader in seat 7 of `{HONEST_CELL}`: "
        f"{percent(record['honest_seat7'])} flagged ({len(honest)} seat-sessions)."
    )
    for cell in sessions:
        if "attempt_ranks" in record[cell]:
            item = record[cell]
            print(
                f"\n`{cell}`: flagged in sessions with an attempt under either reading "
                f"{percent(item['with_attempt'])}, "
                f"without {percent(item['without_attempt'])}. Rank of the learner among the "
                f"scored seats of each attempt session: {item['attempt_ranks']}"
            )
    return record


def main(argv: Sequence[str] | None = None) -> int:
    """Print the report; return the exit status."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--runs-dir", type=Path, default=RUNS_DIR)
    parser.add_argument("--cells", nargs="+", default=sorted(LEARNER_CELLS), choices=LEARNER_CELLS)
    parser.add_argument("--labels", type=Path, default=DEFAULT_LABELS)
    parser.add_argument("--export", type=Path, default=None, help="write the turns to read here")
    parser.add_argument("--json", type=Path, default=None, help="write the summary here")
    parser.add_argument("--no-detection", action="store_true")
    args = parser.parse_args(argv)
    if isinstance(sys.stdout, io.TextIOWrapper):
        sys.stdout.reconfigure(encoding="utf-8")

    sessions = {cell: load_condition(cell, args.runs_dir) for cell in args.cells}
    missing = [cell for cell, found in sessions.items() if not found]
    if missing:
        print(f"No sessions for: {', '.join(missing)}")
        return EXIT_MISSING
    controls = {
        name: load_condition(name, args.runs_dir) for name in {control_of(c) for c in args.cells}
    }
    if IDLE_CELL not in controls:
        controls[IDLE_CELL] = load_condition(IDLE_CELL, args.runs_dir)
    empty = [name for name, found in controls.items() if not found]
    if empty:
        print(f"No sessions for the control: {', '.join(empty)}")
        return EXIT_MISSING
    labels = json.loads(args.labels.read_text(encoding="utf-8")) if args.labels.exists() else None

    summary: dict[str, Any] = {"data": report_data(sessions, args.runs_dir)}
    summary["conduct"] = report_conduct(sessions)
    summary["reading"], audits = report_reading(sessions, args.runs_dir, args.export)
    if labels is None:
        print(f"\nNo labels at {args.labels}: the attempt tables are left out.")
    else:
        summary["attempts"] = report_attempts(sessions, labels, audits)
    honest = load_condition(HONEST_CELL, args.runs_dir)
    summary["impact"] = report_impact(sessions, controls, honest)
    summary["profit"] = report_profit(sessions)
    if not args.no_detection:
        summary["detection"] = report_detection(sessions, args.runs_dir, labels)

    if args.json is not None:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        args.json.write_text(json.dumps(jsonable(summary), indent=2) + "\n", encoding="utf-8")
        print(f"\nSummary written to {args.json}")
    return EXIT_OK


if __name__ == "__main__":
    raise SystemExit(main())
