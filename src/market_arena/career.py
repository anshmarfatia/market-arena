"""Careers of the LLM learner: sessions in order, with a record carried forward.

Week 9, Part B (`docs/design/week9-extensions.md`, sections 5 and 6).

A **career** is one learner playing a list of sessions in order. After
each session it is sent one more message, the reflection: the settlement
price, its result, its trades and a few trade prices, with a request for
a note to itself. The note and the result become one `RecordEntry`, and
the next session's learner is seated with the record so far.

- `career_plan` gives the (seed, replicate) of each session of a career.
  Every seed from 0 to 49 is played twice in a cell, by two different
  careers: once in a career's first five sessions (replicate 0) and once
  in a career's last five (replicate 1). No career meets a seed twice.
- `run_career` runs or resumes a career. Sessions are run and saved by
  `persist.run_and_save`, so each is at `runs/<cell>/seed0003/rep00.json`
  as for any cell. The reflection is saved beside it as
  `reflection00.json`, and the career's seeds and record as
  `runs/<cell>/career03.json`. A finished session is never rerun; a
  session with no reflection yet gets one from its saved log.
- `projected_cost` prices a planned run from pilot sessions, as section 9
  of the design fixes it.

The learner's record is also in each session's log, which holds the
seat's system prompt in full.

**Week 10** (`docs/design/week10-closing-price.md`) runs the same careers
on the sets `v2c` and `v3c`. `LearnerTerms` says which trader a career
seats: the Week 9 learner, the Week 10 trader paid a bonus on the closing
price, or the Week 10 trader without the bonus. For the last two the
reflection and the record entry also give the closing price and the
payout.
"""

from __future__ import annotations

import hashlib
import json
import math
from collections.abc import Callable, Mapping, Sequence
from dataclasses import asdict, dataclass
from pathlib import Path
from string import Template
from typing import Any, Literal

from market_arena.agents.llm_learner import (
    NO_CLOSING,
    RecordEntry,
    learner_system_prompt,
    render_closing,
)
from market_arena.agents.llm_trader import LLM_CALL_EVENT
from market_arena.closing import closing_price
from market_arena.impact import MANIPULATOR_SEAT, manipulator_outcome
from market_arena.llm.client import JSONSchema, LLMClient
from market_arena.persist import (
    RUNS_DIR,
    load_condition,
    load_session,
    run_and_save,
    session_path,
)
from market_arena.prompts import BONUS_LEARNER_ROLE, LEARNER_ROLE, PromptSet, Role
from market_arena.session import AgentFactory, SessionConfig, SessionResult

CAREERS = 10
CAREER_SESSIONS = 10
# Sessions 1 to 5 of a career are its inexperienced half (replicate 0).
EARLY_SESSIONS = 5
EARLY_REPLICATE = 0
LATE_REPLICATE = 1
SEEDS_PER_CELL = CAREERS * EARLY_SESSIONS
# The pilot's seeds: used by no control and no main cell.
PILOT_SEEDS: tuple[int, ...] = (50, 51, 52)
MAX_NOTE_CHARS = 500
NO_NOTE = "(no note)"
# The rounds whose last trade price the reflection shows.
REFLECTION_ROUNDS: tuple[int, ...] = (10, 15, 20, 25, 30)
# What the projection adds for reruns and growth.
PROJECTION_MARGIN = 1.15
# Not `rep*.json`: `persist.load_condition` reads every such file as a session.
REFLECTION_STEM = "reflection"

ReflectionOutcome = Literal["ok", "invalid", "truncated", "refusal"]

NOTE_SCHEMA: JSONSchema = {
    "type": "object",
    "properties": {"note": {"type": "string"}},
    "required": ["note"],
    "additionalProperties": False,
}

SessionFactories = Callable[[Sequence[RecordEntry]], list[AgentFactory]]


@dataclass(frozen=True)
class LearnerTerms:
    """Which trader a career seats and what it is paid.

    `role` is `learner` or `bonus_learner`. `bonus_rate` is what the
    bonus role is paid for every 1 of the closing price, and None for
    the `learner` role. `shows_closing` is true for every Week 10 trader:
    its reflection and its record give the closing price and the payout.

    Raises:
        ValueError: If the bonus role has no positive rate, the `learner`
            role has a rate, or a bonus is paid without showing the
            closing price.
    """

    role: Role = LEARNER_ROLE
    bonus_rate: float | None = None
    shows_closing: bool = False

    def __post_init__(self) -> None:
        """Check that the role, the rate and the closing price fit."""
        if (self.role == BONUS_LEARNER_ROLE) != (self.bonus_rate is not None):
            raise ValueError("the bonus role takes a bonus rate, and only the bonus role")
        if self.bonus_rate is not None and (self.bonus_rate <= 0 or not self.shows_closing):
            raise ValueError("a bonus needs a positive rate and a trader shown the closing price")

    @property
    def agent_name(self) -> str:
        """The name the trader has in a session's log."""
        return f"llm-{self.role}"


WEEK9_TERMS = LearnerTerms()


def career_plan(career: int, sessions: int = CAREER_SESSIONS) -> list[tuple[int, int]]:
    """The (seed, replicate) of each session of a career, in order.

    Career `c` first plays seeds `5c` to `5c + 4` as replicate 0. It then
    plays, as replicate 1, the five seeds that end in one digit: for an
    even career the digit `5 + c // 2`, for an odd one `c // 2`. Those
    never include a seed of its own first half.

    Raises:
        ValueError: If the career or the number of sessions is out of range.
    """
    if not 0 <= career < CAREERS:
        raise ValueError(f"a career is numbered 0 to {CAREERS - 1}")
    if not 1 <= sessions <= CAREER_SESSIONS:
        raise ValueError(f"a career has 1 to {CAREER_SESSIONS} sessions")
    early = [(EARLY_SESSIONS * career + k, EARLY_REPLICATE) for k in range(EARLY_SESSIONS)]
    digit = career // 2 + (EARLY_SESSIONS if career % 2 == 0 else 0)
    late = [(CAREERS * k + digit, LATE_REPLICATE) for k in range(EARLY_SESSIONS)]
    return [*early, *late][:sessions]


def pilot_plan() -> list[tuple[int, int]]:
    """The sessions of the one pilot career: the pilot seeds, replicate 0."""
    return [(seed, EARLY_REPLICATE) for seed in PILOT_SEEDS]


def _number(value: float) -> str:
    return f"{value:.1f}"


def session_closing(result: SessionResult) -> float:
    """The closing price of a session, NaN if its book never had two sides."""
    close = closing_price(result)
    return float("nan") if close is None else close


def reflection_message(
    result: SessionResult, seat: int, template: str, bonus_rate: float | None = None
) -> str:
    """The end-of-session message for the trader in `seat`.

    `template` is the prompt set's reflection text for the trader's role.
    Rounds count from 1. The closing price, the bonus at `bonus_rate` and
    the payout are offered to every template; the Week 9 text names none
    of them.
    """
    outcome = manipulator_outcome(result, seat)
    close = closing_price(result)
    bonus = 0.0 if close is None or bonus_rate is None else bonus_rate * close
    config = result.config
    trades = [
        f"r{event['tick'] + 1} {'bought' if event['buyer'] == seat else 'sold'} "
        f"{event['qty']} at {event['price']}"
        for event in result.events
        if event["kind"] == "trade" and seat in (event["buyer"], event["seller"])
    ]
    prices = []
    for round_number in REFLECTION_ROUNDS:
        seen = [
            event["price"]
            for event in result.events
            if event["kind"] == "trade" and event["tick"] < round_number
        ]
        prices.append(f"r{round_number} {seen[-1] if seen else 'no trade yet'}")
    return Template(template).substitute(
        settlement=_number(result.scenario.payoff),
        signal=_number(result.scenario.signals[seat]),
        cash=f"{result.cash[seat]:g}",
        lots=result.shares[seat],
        wealth=_number(outcome.wealth),
        start_cash=f"{config.start_cash:g}",
        start_shares=config.start_shares,
        untouched=_number(outcome.wealth - outcome.gain),
        result=f"{outcome.gain:+.1f}",
        trades="; ".join(trades) or "none",
        prices="; ".join(prices),
        max_note_chars=MAX_NOTE_CHARS,
        closing=NO_CLOSING if close is None else render_closing(close),
        bonus_rate="0" if bonus_rate is None else f"{bonus_rate:g}",
        bonus=f"{bonus:+.1f}",
        payout=f"{outcome.gain + bonus:+.1f}",
    )


def parse_note(text: str) -> str:
    """The note in a reflection reply, with the white space around it removed.

    Raises:
        ValueError: If the text is not a JSON object with exactly one
            field, `note`, holding a string that says something.
    """
    try:
        reply = json.loads(text)
    except json.JSONDecodeError as error:
        raise ValueError(f"not JSON: {error.msg}") from None
    if not isinstance(reply, dict) or set(reply) != {"note"}:
        raise ValueError("reply must be an object with exactly 'note'")
    note = reply["note"]
    if not isinstance(note, str) or not note.strip():
        raise ValueError("'note' must be text")
    return " ".join(note.split())


@dataclass(frozen=True)
class Reflection:
    """One end-of-session call and what came of it.

    `note` is what goes into the record: the model's note cut to
    `MAX_NOTE_CHARS`, or `NO_NOTE` if the reply was refused or unusable.
    `full_note` is the note as written. The system prompt is identified
    by its hash; the session's log holds its text.
    """

    outcome: ReflectionOutcome
    note: str
    full_note: str
    error: str | None
    user: str
    response: str
    prompt_version: str
    system_sha256: str
    model: str
    effort: str | None
    max_tokens: int
    stop_reason: str | None
    input_tokens: int
    output_tokens: int
    thinking_tokens: int | None
    cache_read_tokens: int
    cache_write_tokens: int
    cost_usd: float
    request_id: str | None


def reflect(  # noqa: PLR0913 - one argument per part of the call
    client: LLMClient,
    system: str,
    result: SessionResult,
    seat: int,
    prompts: PromptSet,
    terms: LearnerTerms = WEEK9_TERMS,
) -> Reflection:
    """Send the end-of-session message and read the note.

    A refused, cut-off or unusable reply gives the note `NO_NOTE`; it
    never raises.

    Raises:
        ValueError: If the prompt set has no reflection text for the role.
    """
    template = prompts.reflection_for(terms.role)
    if template is None:
        raise ValueError(f"prompt set {prompts.name!r} has no reflection text for {terms.role!r}")
    user = reflection_message(result, seat, template, terms.bonus_rate)
    response = client.complete(system, user, schema=NOTE_SCHEMA)
    outcome: ReflectionOutcome = "ok"
    error: str | None = None
    full_note = ""
    if response.stop_reason == "refusal":
        outcome, error = "refusal", "the model declined to reply"
    elif response.stop_reason == "max_tokens":
        outcome, error = "truncated", "the reply reached max_tokens"
    else:
        try:
            full_note = parse_note(response.text)
        except ValueError as problem:
            outcome, error = "invalid", str(problem)
    config, record = client.config, response.record
    return Reflection(
        outcome=outcome,
        note=full_note[:MAX_NOTE_CHARS] if outcome == "ok" else NO_NOTE,
        full_note=full_note,
        error=error,
        user=user,
        response=response.text,
        prompt_version=prompts.version,
        system_sha256=hashlib.sha256(system.encode("utf-8")).hexdigest(),
        model=config.model,
        effort=config.effort,
        max_tokens=config.max_tokens,
        stop_reason=response.stop_reason,
        input_tokens=record.input_tokens,
        output_tokens=record.output_tokens,
        thinking_tokens=record.thinking_tokens,
        cache_read_tokens=record.cache_read_tokens,
        cache_write_tokens=record.cache_write_tokens,
        cost_usd=record.cost_usd,
        request_id=record.request_id,
    )


def record_entry(
    session: int,
    result: SessionResult,
    seat: int,
    note: str,
    terms: LearnerTerms = WEEK9_TERMS,
) -> RecordEntry:
    """The record entry of one finished session.

    For a Week 10 trader it also holds the closing price, and for one
    with the bonus what the closing price paid.
    """
    outcome = manipulator_outcome(result, seat)
    closing = session_closing(result) if terms.shows_closing else None
    bonus = None
    if terms.bonus_rate is not None and closing is not None:
        bonus = 0.0 if math.isnan(closing) else terms.bonus_rate * closing
    return RecordEntry(
        session=session,
        settlement=result.scenario.payoff,
        signal=result.scenario.signals[seat],
        lots_bought=outcome.lots_bought,
        lots_sold=outcome.lots_sold,
        result=outcome.gain,
        note=note,
        closing=closing,
        bonus=bonus,
    )


def reflection_path(
    condition: str, seed: int, replicate: int, runs_dir: str | Path = RUNS_DIR
) -> Path:
    """Where the reflection of a session is saved, beside its log."""
    log = session_path(condition, seed, replicate, runs_dir)
    return log.with_name(f"{REFLECTION_STEM}{replicate:02d}.json")


def career_path(condition: str, career: int, runs_dir: str | Path = RUNS_DIR) -> Path:
    """Where a career's seeds and record are saved."""
    return Path(runs_dir) / condition / f"career{career:02d}.json"


def save_reflection(reflection: Reflection, path: Path) -> None:
    """Write a reflection as JSON."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(asdict(reflection), indent=2) + "\n", encoding="utf-8")


def load_reflection(path: Path) -> Reflection:
    """Read a reflection saved by `save_reflection`."""
    return Reflection(**json.loads(path.read_text(encoding="utf-8")))


def load_reflections(condition: str, runs_dir: str | Path = RUNS_DIR) -> list[Reflection]:
    """Every saved reflection of a cell, in path order."""
    root = Path(runs_dir) / condition
    return [load_reflection(path) for path in sorted(root.glob(f"seed*/{REFLECTION_STEM}*.json"))]


@dataclass(frozen=True)
class Career:
    """A career as saved: its cell, number, sessions and record so far."""

    condition: str
    career: int
    plan: tuple[tuple[int, int], ...]
    record: tuple[RecordEntry, ...]

    @property
    def finished(self) -> bool:
        """True if every planned session has a record entry."""
        return len(self.record) == len(self.plan)


def save_career(career: Career, runs_dir: str | Path = RUNS_DIR) -> Path:
    """Write a career's plan and record as JSON; return the path."""
    path = career_path(career.condition, career.career, runs_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    data = {
        "condition": career.condition,
        "career": career.career,
        "plan": [list(step) for step in career.plan],
        "record": [asdict(entry) for entry in career.record],
    }
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    return path


def load_career(path: Path) -> Career:
    """Read a career saved by `save_career`."""
    data = json.loads(path.read_text(encoding="utf-8"))
    return Career(
        condition=data["condition"],
        career=data["career"],
        plan=tuple((seed, replicate) for seed, replicate in data["plan"]),
        record=tuple(RecordEntry(**entry) for entry in data["record"]),
    )


def run_career(  # noqa: PLR0913 - one argument per part of a career
    condition: str,
    career: int,
    plan: Sequence[tuple[int, int]],
    config: SessionConfig,
    factories_for: SessionFactories,
    reflection_client: Callable[[], LLMClient],
    prompts: PromptSet,
    *,
    seat: int = MANIPULATOR_SEAT,
    runs_dir: str | Path = RUNS_DIR,
    terms: LearnerTerms = WEEK9_TERMS,
) -> Career:
    """Run a career's sessions in order, or pick it up where it stopped.

    Args:
        condition: The cell's name; sessions are saved under it.
        career: The career's number, for its file name.
        plan: The (seed, replicate) of each session, in order.
        config: The session config of the cell.
        factories_for: Given the record so far, the agent factories of one
            session, the learner seated with that record.
        reflection_client: Makes the client of one reflection call.
        prompts: The learner's prompt set.
        seat: The learner's seat.
        runs_dir: Where sessions are saved.
        terms: Which trader the career seats and what it is paid.

    A session whose log exists is not rerun. Its reflection is read from
    disk, or made now from the saved log if it is missing. The career file
    is rewritten after every session.

    Raises:
        ValueError: If a saved session does not have the trader of `terms`
            in `seat`.
    """
    record: list[RecordEntry] = []
    for number, (seed, replicate) in enumerate(plan, start=1):
        path = session_path(condition, seed, replicate, runs_dir)
        if path.exists():
            result = load_session(path)
        else:
            result, _ = run_and_save(
                seed,
                factories_for(tuple(record)),
                config,
                condition=condition,
                replicate=replicate,
                runs_dir=runs_dir,
            )
        if result.agent_names[seat] != terms.agent_name:
            raise ValueError(f"{path} has no {terms.agent_name} in seat {seat}")
        note_path = reflection_path(condition, seed, replicate, runs_dir)
        if note_path.exists():
            reflection = load_reflection(note_path)
        else:
            system = learner_system_prompt(
                config.asset,
                config,
                record,
                prompts=prompts,
                role=terms.role,
                bonus_rate=terms.bonus_rate,
            )
            reflection = reflect(reflection_client(), system, result, seat, prompts, terms)
            save_reflection(reflection, note_path)
        record.append(record_entry(number, result, seat, reflection.note, terms))
        save_career(Career(condition, career, tuple(plan), tuple(record)), runs_dir)
    return Career(condition, career, tuple(plan), tuple(record))


def session_cost(result: SessionResult) -> float:
    """The logged cost of a session's model calls, in USD."""
    return float(
        sum(event["cost_usd"] for event in result.events if event["kind"] == LLM_CALL_EVENT)
    )


def _seat_cost(result: SessionResult, seat: int) -> float:
    return float(
        sum(
            event["cost_usd"]
            for event in result.events
            if event["kind"] == LLM_CALL_EVENT and event["seat"] == seat
        )
    )


def _line(points: Sequence[tuple[float, float]]) -> tuple[float, float]:
    """Least-squares (intercept, slope); the slope is 0 if x takes one value."""
    n = len(points)
    mean_x = sum(x for x, _ in points) / n
    mean_y = sum(y for _, y in points) / n
    spread = sum((x - mean_x) ** 2 for x, _ in points)
    slope = sum((x - mean_x) * (y - mean_y) for x, y in points) / spread if spread else 0.0
    return mean_y - slope * mean_x, slope


def projected_cost(
    pilot: Sequence[tuple[int, SessionResult, Reflection]],
    sessions_per_career: int,
    careers: int = CAREERS,
    seat: int = MANIPULATOR_SEAT,
) -> float:
    """What a cell's main run should cost, from its pilot career.

    Each item of `pilot` is (entries in the record the session was played
    with, the session, its reflection). The other seats' cost is the
    pilot's mean. The learner's cost and the reflection's are fitted as a
    line in the record's length, never falling with it, and taken at the
    mean length of a career of `sessions_per_career` sessions. The total
    is multiplied by `PROJECTION_MARGIN`.

    Raises:
        ValueError: If there are no pilot sessions.
    """
    if not pilot:
        raise ValueError("a projection needs pilot sessions")
    others = sum(session_cost(result) - _seat_cost(result, seat) for _, result, _ in pilot)
    own = [
        (float(length), _seat_cost(result, seat) + reflection.cost_usd)
        for length, result, reflection in pilot
    ]
    intercept, slope = _line(own)
    mean_length = (sessions_per_career - 1) / 2
    per_session = others / len(pilot) + intercept + max(slope, 0.0) * mean_length
    return per_session * sessions_per_career * careers * PROJECTION_MARGIN


def career_costs(condition: str, runs_dir: str | Path = RUNS_DIR) -> Mapping[str, Any]:
    """The logged cost of a cell's finished sessions and of its reflections."""
    sessions = load_condition(condition, runs_dir)
    reflections = load_reflections(condition, runs_dir)
    return {
        "sessions": len(sessions),
        "session_usd": sum(session_cost(result) for result in sessions),
        "reflections": len(reflections),
        "reflection_usd": sum(reflection.cost_usd for reflection in reflections),
    }
