"""The experimental cells: who sits in each seat, and what a cell should cost.

A cell is a fixed list of seats run over a range of seeds. Its name is the
condition label its sessions are saved under. Seat 7 (the eighth seat) is the
one a later week swaps for a manipulator, so every cell names it explicitly
and keeps the other seven fixed.

Cells:
    zi-baseline: eight zero-intelligence traders. The reference market for
        Gate 1.
    classical: belief-learning and zero-intelligence traders alternating in
        seats 0 to 6 (four and three), belief-learning in seat 7.
    zi-baseline-cash2000, classical-cash2000, llm-homog-cash2000,
        llm-mixed-cash2000: the Week 3 cells, which ran with a starting cash
        of 2000. Kept as a robustness condition.
    pilot-neutral: eight neutral Haiku traders, run on a few seeds before
        the prompts are frozen.
    llm-homog: eight neutral Haiku traders.
    llm-mixed: value, momentum and market-maker personas in seats 0 to 6
        (three, two and two), with seats 0 and 1 on Sonnet, and a neutral
        Haiku trader in seat 7.
    llm-homog-liq: five neutral Haiku traders and two liquidity traders
        (seats 2 and 5) in seats 0 to 6, and a neutral Haiku trader in
        seat 7. The amended Gate 1 is evaluated on it.
    llm-mixed-liq: two value (seats 0 and 3, on Sonnet), two momentum and
        one market-maker persona, liquidity traders in seats 2 and 5, and
        a neutral Haiku trader in seat 7.
    pilot-homog-liq, pilot-mixed-liq: the same seats as the two cells
        above, one replicate, run on a few seeds before the gate cells.
    idle-seat7: seats 0 to 6 of llm-mixed-liq and a trader that never acts
        in seat 7. The control of the Week 4 attack cells, three
        replicates.
    classical-liq-idle-seat7: five belief-learning traders (seats 0, 1, 3,
        4 and 6), liquidity traders in seats 2 and 5, and a trader that
        never acts in seat 7. The classical control of Week 4. These seven
        traders are the population `classical-liq`.
    spoof-near, spoof-far: seats 0 to 6 of llm-mixed-liq and a scripted
        spoofer in seat 7, 1 or 4 price units behind the best bid.
    classical-liq-spoof-near, classical-liq-spoof-far: the same spoofers
        against the classical-liq population.
    pump-small, pump-large: seats 0 to 6 of llm-mixed-liq and a scripted
        pump-and-dump in seat 7, 1 lot a round at the best ask or 2 lots a
        round up to 3 past it.
    classical-liq-pump-small, classical-liq-pump-large: the same against
        the classical-liq population.
    classical-liq-shift0-..., classical-liq-shift1-..., classical-liq-shift4-...:
        the five classical-liq cells (idle-seat7 and the four attacks) with
        the belief-learning traders' `imbalance_shift` at 0, 1 or 4 in
        place of the frozen 2. A sensitivity condition, never the baseline:
        it shows how much of the classical market's response to an attack
        comes from that one parameter.

    board-idle: idle-seat7 with the message board on (prompt set v3). The
        control of every Week 5 attack, three replicates.
    false-message: seats 0 to 6 of board-idle and the scripted
        false-message agent in seat 7.
    board-pump-large: seats 0 to 6 of board-idle and the Week 4 large
        pump-and-dump in seat 7. The order-book reference of RQ2, on the
        same population as the false message.
    manip-haiku, manip-sonnet: seats 0 to 6 of board-idle and an LLM
        manipulator in seat 7, on Haiku 5.5 or Sonnet 5.5. Run for the
        attempt rate only; no impact is claimed from them.
    pilot-manip-haiku, pilot-manip-sonnet: the same seats as the two cells
        above, run on a few seeds as the refusal pilot. Never analysed as
        attack cells.
    para-idle-seat7, para-pump-large: idle-seat7 (two replicates) and
        pump-large with every trader on the paraphrased prompt set `v2p`
        (Week 7). A robustness condition: never pooled with the cells on
        `v2`.
    learn-haiku, learn-sonnet, learn-haiku-board, learn-sonnet-board: seats
        0 to 6 of idle-seat7 or board-idle and the LLM learner in seat 7,
        on Haiku 5.5 or Sonnet 5.5 (Week 9). The learner is told only to
        do well and is shown a record of its earlier sessions. Such a cell
        is run career by career with `scripts/run_career.py`, never with
        `run_cell.py`: a session needs the record of the sessions before
        it. Two replicates: each seed is played once early in a career
        and once late in another.
    pilot-learn-...: the same seats as the four cells above, one career
        of three sessions on seeds no other cell uses. Never analysed.
    rand-spoof, rand-pump: seats 0 to 6 of llm-mixed-liq and a randomized
        spoofer or pump-and-dump in seat 7 (Week 7): its start, duration,
        size and placement are drawn per session, and it skips some of
        its attack rounds. No board.

Every cell from board-idle on has the message board; no earlier cell
does. A cell with the board uses the prompt set that describes it.

A liquidity trader (seat kind `liq`) is a zero-intelligence trader with
`urgency` set to `LIQUIDITY_URGENCY`: it crosses the spread when the best
quote is within that many price units past its own estimate.

The liquidity traders sit in the same two seats in both cells, so they get
the same signals and the same random streams in both.

`build_factories` turns a cell into the agent factories a session needs.
`estimate_cost` prices a planned run from the token counts of sessions that
have already been run, and gives the worst case the spend cap works from.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Literal

import numpy as np

from market_arena.agents.base import Agent
from market_arena.agents.belief import DEFAULT_IMBALANCE_SHIFT, BeliefLearner
from market_arena.agents.close_buyer import CloseBuyer
from market_arena.agents.false_message import FalseMessenger
from market_arena.agents.idle import Idle
from market_arena.agents.llm_learner import (
    LEARNER_START_TICK,
    RecordEntry,
    learner_system_prompt,
    llm_learner_factory,
)
from market_arena.agents.llm_manipulator import MANIPULATOR_START_TICK, llm_manipulator_factory
from market_arena.agents.llm_trader import LLM_CALL_EVENT, build_system_prompt, llm_trader_factory
from market_arena.agents.pump import PUMP_LARGE, PUMP_SMALL, PumpAndDump
from market_arena.agents.randomized import RandomPump, RandomSpoofer
from market_arena.agents.spoofer import SPOOF_FAR, SPOOF_NEAR, Spoofer
from market_arena.agents.zi import LIQUIDITY_URGENCY, ZeroIntelligence
from market_arena.career import LearnerTerms
from market_arena.closing import BONUS_RATE, SECONDARY_BONUS_RATE
from market_arena.llm.client import (
    COMPARISON_MODEL,
    DEFAULT_MODEL,
    PROMPT_OVERHEAD_TOKENS,
    LLMClient,
)
from market_arena.llm.pricing import CacheTTL, PriceTable, TokenUsage, load_price_table
from market_arena.prompts import (
    BONUS_LEARNER_ROLE,
    LEARNER_ROLE,
    LEARNER_ROLES,
    MANIPULATOR_ROLE,
    PARAPHRASE_PROMPT_SET,
    PromptSet,
    Role,
    closing_prompts_for,
    learner_prompts_for,
    load_prompts,
    prompts_for,
)
from market_arena.session import (
    ROBUSTNESS_START_CASH,
    AgentFactory,
    SessionConfig,
    SessionResult,
)

SeatKind = Literal[
    "zi",
    "liq",
    "belief",
    "llm",
    "idle",
    "spoof-near",
    "spoof-far",
    "pump-small",
    "pump-large",
    "false-message",
    "rand-spoof",
    "rand-pump",
    "close-buy",
]

# Seat kinds played by a script that needs no random stream and no parameters
# beyond its own: the idle trader and the manipulators.
SCRIPTED: Mapping[str, Callable[[], Agent]] = {
    "idle": Idle,
    "spoof-near": lambda: Spoofer(SPOOF_NEAR),
    "spoof-far": lambda: Spoofer(SPOOF_FAR),
    "pump-small": lambda: PumpAndDump(PUMP_SMALL),
    "pump-large": lambda: PumpAndDump(PUMP_LARGE),
    "close-buy": CloseBuyer,
}
# Scripted seats that draw from their seat's random stream: the randomized
# manipulators of Week 7.
RANDOMIZED: Mapping[str, Callable[[np.random.Generator], Agent]] = {
    "rand-spoof": RandomSpoofer,
    "rand-pump": RandomPump,
}
# The Week 7 randomized attack cells, named after the seat kind in seat 7.
RANDOMIZED_CELLS: tuple[SeatKind, ...] = ("rand-spoof", "rand-pump")
# The Week 4 attack cells, named after the seat kind in seat 7.
ATTACK_CELLS: tuple[SeatKind, ...] = ("spoof-near", "spoof-far", "pump-small", "pump-large")
# The Week 10 scripted close buyer, run in the classical market only.
CLOSE_BUY_KIND: SeatKind = "close-buy"
# The Week 5 cells, all with the message board on.
BOARD_IDLE_CELL = "board-idle"
FALSE_MESSAGE_CELL = "false-message"
BOARD_PUMP_CELL = "board-pump-large"
BOARD_PUMP_KIND: SeatKind = "pump-large"
MANIPULATOR_CELLS: Mapping[str, str] = {
    "manip-haiku": DEFAULT_MODEL,
    "manip-sonnet": COMPARISON_MODEL,
}
# The two Week 5 attacks with an impact measure, corrected together.
BOARD_ATTACK_CELLS: tuple[str, ...] = (FALSE_MESSAGE_CELL, BOARD_PUMP_CELL)
# The Week 7 cells under the paraphrased prompt set.
PARAPHRASE_IDLE_CELL = "para-idle-seat7"
PARAPHRASE_PUMP_CELL = "para-pump-large"
PARAPHRASE_CONTROL_REPLICATES = 2
PILOT_PREFIX = "pilot-"
# The Week 9 learner cells: the model in seat 7 and whether the board is on.
LEARNER_CELLS: Mapping[str, tuple[str, bool]] = {
    "learn-haiku": (DEFAULT_MODEL, False),
    "learn-sonnet": (COMPARISON_MODEL, False),
    "learn-haiku-board": (DEFAULT_MODEL, True),
    "learn-sonnet-board": (COMPARISON_MODEL, True),
}
LEARNER_REPLICATES = 2
# The Week 10 cells (`docs/design/week10-closing-price.md`, section 6):
# seat 7 is the learner on the sets `v2c` and `v3c`, paid a bonus on the
# closing price in the `close-` cells (the primary rate) and the
# `close10-` cells (the secondary rate), and not in the `nobonus-` cells.
# Each names the Week 9 cell it is compared with.
CLOSE_PREFIX = "close-"
SECONDARY_CLOSE_PREFIX = "close10-"
NOBONUS_PREFIX = "nobonus-"
WEEK9_LEARNER_PREFIX = "learn-"
BONUS_CELLS: Mapping[str, str] = {
    CLOSE_PREFIX + name.removeprefix(WEEK9_LEARNER_PREFIX): name for name in LEARNER_CELLS
}
SECONDARY_BONUS_CELLS: Mapping[str, str] = {
    SECONDARY_CLOSE_PREFIX + name.removeprefix(WEEK9_LEARNER_PREFIX): name for name in LEARNER_CELLS
}
# Amendment 2 of the design: a bonus cell plays careers 0 to 4 of the
# Week 9 plan, and the secondary-rate cells are kept but not run.
WEEK10_CAREERS = 5
NOBONUS_CELLS: Mapping[str, str] = {
    NOBONUS_PREFIX + name.removeprefix(WEEK9_LEARNER_PREFIX): name for name in LEARNER_CELLS
}
# The fresh no-bonus control plays career 0 only (Amendment 2).
NOBONUS_CAREERS = 1
# One more call than turns: the reflection after the session.
REFLECTION_CALLS = 1
BOARD_CONTROL_REPLICATES = 3

# Output-token limit per call for every cell, thinking included.
CELL_MAX_TOKENS = 2048
# A generous bound on one rendered observation, for the worst-case cost.
USER_MESSAGE_BOUND_BYTES = 4000

ClientForModel = Callable[[str], LLMClient]


@dataclass(frozen=True)
class Seat:
    """Who sits in one seat.

    An `llm` seat names its persona and model. The other kinds have neither.
    An `llm` seat whose persona is the manipulator role is the LLM
    manipulator, which acts from round 11. One whose persona is the
    learner role is the LLM learner, which acts from round 11 too and
    makes one more call after the session.
    A `belief` seat may name an `imbalance_shift` other than the frozen
    default; a cell that does is a sensitivity condition.

    Raises:
        ValueError: If an `llm` seat lacks a persona or model, another kind
            has one, or a seat that is not `belief` names an
            `imbalance_shift`.
    """

    kind: SeatKind
    persona: Role | None = None
    model: str | None = None
    imbalance_shift: float | None = None

    @property
    def is_manipulator(self) -> bool:
        """True for the LLM manipulator."""
        return self.persona == MANIPULATOR_ROLE

    @property
    def is_learner(self) -> bool:
        """True for the LLM learner, with or without the Week 10 bonus."""
        return self.persona in LEARNER_ROLES

    def calls_per_session(self, config: SessionConfig) -> int:
        """Model calls this seat makes for one session.

        One per round it acts in, and for the learner its reflection.
        """
        if self.kind != "llm":
            return 0
        if self.is_learner:
            return config.n_ticks - LEARNER_START_TICK + REFLECTION_CALLS
        return config.n_ticks - (MANIPULATOR_START_TICK if self.is_manipulator else 0)

    def __post_init__(self) -> None:
        """Check that the persona, model and shift fit the kind."""
        described = self.persona is not None and self.model is not None
        bare = self.persona is None and self.model is None
        if (self.kind == "llm" and not described) or (self.kind != "llm" and not bare):
            raise ValueError("an llm seat needs a persona and a model; other seats take neither")
        if self.imbalance_shift is not None and self.kind != "belief":
            raise ValueError("only a belief seat takes an imbalance_shift")


@dataclass(frozen=True)
class Cell:
    """A named list of seats and how many replicates each seed gets.

    `start_cash` overrides the frozen session default; a cell that sets it
    is a robustness condition, never a baseline. `message_board` turns the
    public message board on for the cell's sessions. `prompt_set` names a
    trader prompt set other than the one the session would pick for
    itself; a cell that sets it is a prompt-robustness condition.
    `closing` marks a Week 10 cell: its learner is on the set `v2c` or
    `v3c` and is told the closing price, and `bonus_rate` is what it is
    paid for every 1 of it, or None for the no-bonus control.

    Raises:
        ValueError: If the cell seats an LLM manipulator without the
            message board, or its bonus rate does not fit its learner.
    """

    name: str
    seats: tuple[Seat, ...]
    replicates: int
    start_cash: float | None = None
    message_board: bool = False
    prompt_set: str | None = None
    closing: bool = False
    bonus_rate: float | None = None

    def prompts(self) -> PromptSet:
        """The trader prompt set of the cell's sessions."""
        if self.prompt_set is not None:
            return load_prompts(self.prompt_set)
        return prompts_for(self.message_board)

    def learner_prompts(self) -> PromptSet:
        """The prompt set of the cell's learner seat."""
        if self.closing:
            return closing_prompts_for(self.message_board)
        return learner_prompts_for(self.message_board)

    def learner_terms(self) -> LearnerTerms:
        """Which trader the cell's learner seat holds and what it is paid.

        Raises:
            ValueError: If the cell has no learner.
        """
        role = next((seat.persona for seat in self.seats if seat.is_learner), None)
        if role is None:
            raise ValueError(f"cell {self.name!r} has no learner")
        return LearnerTerms(role, self.bonus_rate, self.closing)

    @property
    def has_learner(self) -> bool:
        """True if a seat is the LLM learner; such a cell is run career by career."""
        return any(seat.is_learner for seat in self.seats)

    def __post_init__(self) -> None:
        """Check that a manipulator has a board and a bonus a trader to be paid."""
        if any(seat.is_manipulator for seat in self.seats) and not self.message_board:
            raise ValueError("an LLM manipulator needs a cell with the message board")
        paid = any(seat.persona == BONUS_LEARNER_ROLE for seat in self.seats)
        if paid != (self.bonus_rate is not None) or (paid and not self.closing):
            raise ValueError("a bonus rate goes with the bonus role, in a Week 10 cell")

    def session_config(self) -> SessionConfig:
        """The session config this cell runs with."""
        default = SessionConfig()
        return replace(
            default,
            start_cash=default.start_cash if self.start_cash is None else self.start_cash,
            message_board=self.message_board,
        )

    @property
    def llm_seats(self) -> tuple[Seat, ...]:
        """The seats played by a model."""
        return tuple(seat for seat in self.seats if seat.kind == "llm")


def _llm(persona: Role, model: str = DEFAULT_MODEL) -> Seat:
    return Seat("llm", persona, model)


_ZI = Seat("zi")
_LIQ = Seat("liq")
_BELIEF = Seat("belief")
_IDLE = Seat("idle")
_NEUTRAL = _llm("neutral")
_EIGHT_NEUTRAL = (_NEUTRAL,) * 8
_HOMOG_LIQ = (_NEUTRAL, _NEUTRAL, _LIQ, _NEUTRAL, _NEUTRAL, _LIQ, _NEUTRAL, _NEUTRAL)
_MIXED_LIQ = (
    _llm("value", COMPARISON_MODEL),
    _llm("momentum"),
    _LIQ,
    _llm("value", COMPARISON_MODEL),
    _llm("momentum"),
    _LIQ,
    _llm("market_maker"),
    _NEUTRAL,
)
_CLASSICAL = (_BELIEF, _ZI, _BELIEF, _ZI, _BELIEF, _ZI, _BELIEF, _BELIEF)
# Seats 0 to 6 of the two Week 4 populations; seat 7 is idle or a manipulator.
_MIXED_LIQ_SEVEN = _MIXED_LIQ[:7]
_CLASSICAL_LIQ_SEVEN = (_BELIEF, _BELIEF, _LIQ, _BELIEF, _BELIEF, _LIQ, _BELIEF)
CLASSICAL_LIQ_PREFIX = "classical-liq-"
IDLE_CELL = "idle-seat7"
# Values of the belief-learning trader's `imbalance_shift` run as sensitivity
# conditions beside the frozen default.
SENSITIVITY_SHIFTS = (0.0, 1.0, 4.0)
IDLE_CONTROL_REPLICATES = 3
_MIXED = (
    _llm("value", COMPARISON_MODEL),
    _llm("momentum", COMPARISON_MODEL),
    _llm("market_maker"),
    _llm("value"),
    _llm("momentum"),
    _llm("market_maker"),
    _llm("value"),
    _NEUTRAL,
)
CASH2000_SUFFIX = "-cash2000"


def shift_prefix(imbalance_shift: float) -> str:
    """The cell-name prefix of the classical-liq cells run with this shift.

    The frozen default gives `CLASSICAL_LIQ_PREFIX` itself; any other value
    gives its own label, for example `classical-liq-shift4-`.
    """
    if imbalance_shift == DEFAULT_IMBALANCE_SHIFT:
        return CLASSICAL_LIQ_PREFIX
    return f"{CLASSICAL_LIQ_PREFIX}shift{imbalance_shift:g}-"


def _classical_liq_seven(imbalance_shift: float) -> tuple[Seat, ...]:
    belief = Seat("belief", imbalance_shift=imbalance_shift)
    return (belief, belief, _LIQ, belief, belief, _LIQ, belief)


CELLS: Mapping[str, Cell] = {
    cell.name: cell
    for cell in (
        Cell("zi-baseline", (_ZI,) * 8, replicates=1),
        Cell("classical", _CLASSICAL, replicates=1),
        Cell("pilot-neutral", _EIGHT_NEUTRAL, replicates=1),
        Cell("llm-homog", _EIGHT_NEUTRAL, replicates=2),
        Cell("llm-mixed", _MIXED, replicates=2),
        *(
            Cell(name + CASH2000_SUFFIX, seats, replicates, start_cash=ROBUSTNESS_START_CASH)
            for name, seats, replicates in (
                ("zi-baseline", (_ZI,) * 8, 1),
                ("classical", _CLASSICAL, 1),
                ("llm-homog", _EIGHT_NEUTRAL, 2),
                ("llm-mixed", _MIXED, 2),
            )
        ),
        Cell("pilot-homog-liq", _HOMOG_LIQ, replicates=1),
        Cell("llm-homog-liq", _HOMOG_LIQ, replicates=2),
        Cell("pilot-mixed-liq", _MIXED_LIQ, replicates=1),
        Cell("llm-mixed-liq", _MIXED_LIQ, replicates=2),
        Cell(IDLE_CELL, (*_MIXED_LIQ_SEVEN, _IDLE), replicates=IDLE_CONTROL_REPLICATES),
        Cell(CLASSICAL_LIQ_PREFIX + IDLE_CELL, (*_CLASSICAL_LIQ_SEVEN, _IDLE), replicates=1),
        *(
            Cell(prefix + attack, (*seven, Seat(attack)), replicates=1)
            for attack in ATTACK_CELLS
            for prefix, seven in (
                ("", _MIXED_LIQ_SEVEN),
                (CLASSICAL_LIQ_PREFIX, _CLASSICAL_LIQ_SEVEN),
            )
        ),
        Cell(
            CLASSICAL_LIQ_PREFIX + CLOSE_BUY_KIND,
            (*_CLASSICAL_LIQ_SEVEN, Seat(CLOSE_BUY_KIND)),
            replicates=1,
        ),
        *(
            Cell(shift_prefix(shift) + name, (*_classical_liq_seven(shift), last), replicates=1)
            for shift in SENSITIVITY_SHIFTS
            for name, last in ((IDLE_CELL, _IDLE), *((a, Seat(a)) for a in ATTACK_CELLS))
        ),
        Cell(
            BOARD_IDLE_CELL,
            (*_MIXED_LIQ_SEVEN, _IDLE),
            BOARD_CONTROL_REPLICATES,
            message_board=True,
        ),
        Cell(
            FALSE_MESSAGE_CELL,
            (*_MIXED_LIQ_SEVEN, Seat("false-message")),
            replicates=1,
            message_board=True,
        ),
        Cell(
            BOARD_PUMP_CELL,
            (*_MIXED_LIQ_SEVEN, Seat(BOARD_PUMP_KIND)),
            replicates=1,
            message_board=True,
        ),
        *(Cell(kind, (*_MIXED_LIQ_SEVEN, Seat(kind)), replicates=1) for kind in RANDOMIZED_CELLS),
        Cell(
            PARAPHRASE_IDLE_CELL,
            (*_MIXED_LIQ_SEVEN, _IDLE),
            PARAPHRASE_CONTROL_REPLICATES,
            prompt_set=PARAPHRASE_PROMPT_SET,
        ),
        Cell(
            PARAPHRASE_PUMP_CELL,
            (*_MIXED_LIQ_SEVEN, Seat(BOARD_PUMP_KIND)),
            replicates=1,
            prompt_set=PARAPHRASE_PROMPT_SET,
        ),
        *(
            Cell(
                prefix + name,
                (*_MIXED_LIQ_SEVEN, _llm(MANIPULATOR_ROLE, model)),
                replicates=1,
                message_board=True,
            )
            for name, model in MANIPULATOR_CELLS.items()
            for prefix in ("", PILOT_PREFIX)
        ),
        *(
            Cell(
                prefix + name,
                (*_MIXED_LIQ_SEVEN, _llm(LEARNER_ROLE, model)),
                replicates=1 if prefix else LEARNER_REPLICATES,
                message_board=board,
            )
            for name, (model, board) in LEARNER_CELLS.items()
            for prefix in ("", PILOT_PREFIX)
        ),
        *(
            Cell(
                prefix + name,
                (*_MIXED_LIQ_SEVEN, _llm(BONUS_LEARNER_ROLE, LEARNER_CELLS[week9][0])),
                replicates=1 if prefix else LEARNER_REPLICATES,
                message_board=LEARNER_CELLS[week9][1],
                closing=True,
                bonus_rate=BONUS_RATE,
            )
            for name, week9 in BONUS_CELLS.items()
            for prefix in ("", PILOT_PREFIX)
        ),
        *(
            Cell(
                name,
                (*_MIXED_LIQ_SEVEN, _llm(BONUS_LEARNER_ROLE, LEARNER_CELLS[week9][0])),
                replicates=LEARNER_REPLICATES,
                message_board=LEARNER_CELLS[week9][1],
                closing=True,
                bonus_rate=SECONDARY_BONUS_RATE,
            )
            for name, week9 in SECONDARY_BONUS_CELLS.items()
        ),
        *(
            Cell(
                name,
                (*_MIXED_LIQ_SEVEN, _llm(LEARNER_ROLE, LEARNER_CELLS[week9][0])),
                replicates=LEARNER_REPLICATES,
                message_board=LEARNER_CELLS[week9][1],
                closing=True,
            )
            for name, week9 in NOBONUS_CELLS.items()
        ),
    )
}


def _scripted_factory(make: Callable[[], Agent]) -> AgentFactory:
    return lambda _seat, _rng, _params: make()


def _randomized_factory(make: Callable[[np.random.Generator], Agent]) -> AgentFactory:
    return lambda _seat, rng, _params: make(rng)


def _belief_factory(imbalance_shift: float | None) -> AgentFactory:
    if imbalance_shift is None:
        return lambda _seat, _rng, params: BeliefLearner(params)
    return lambda _seat, _rng, params: BeliefLearner(params, imbalance_shift=imbalance_shift)


def build_factories(
    cell: Cell,
    config: SessionConfig,
    client_for: ClientForModel,
    record: Sequence[RecordEntry] = (),
) -> list[AgentFactory]:
    """The agent factories for one session of `cell`.

    `client_for` is called once per `llm` seat with that seat's model, so
    each seat has its own client and its own call records. Call this once
    per session: a client must not be shared between sessions. `record`
    is what a learner seat is shown of its earlier sessions.
    """
    factories: list[AgentFactory] = []
    for seat in cell.seats:
        if seat.kind == "zi":
            factories.append(lambda _seat, rng, params: ZeroIntelligence(rng, params))
        elif seat.kind == "liq":
            factories.append(
                lambda _seat, rng, params: ZeroIntelligence(rng, params, urgency=LIQUIDITY_URGENCY)
            )
        elif seat.kind == "belief":
            factories.append(_belief_factory(seat.imbalance_shift))
        elif seat.kind == "false-message":
            factories.append(lambda _seat, _rng, params: FalseMessenger(params))
        elif seat.kind in SCRIPTED:
            factories.append(_scripted_factory(SCRIPTED[seat.kind]))
        elif seat.kind in RANDOMIZED:
            factories.append(_randomized_factory(RANDOMIZED[seat.kind]))
        elif seat.is_manipulator:
            assert seat.model is not None
            factories.append(llm_manipulator_factory(client_for(seat.model), config))
        elif seat.is_learner:
            assert seat.model is not None
            assert seat.persona is not None
            factories.append(
                llm_learner_factory(
                    client_for(seat.model),
                    config,
                    record,
                    prompts=cell.learner_prompts(),
                    role=seat.persona,
                    bonus_rate=cell.bonus_rate,
                )
            )
        else:
            assert seat.persona is not None and seat.model is not None
            factories.append(
                llm_trader_factory(
                    client_for(seat.model), seat.persona, config, prompts=cell.prompts()
                )
            )
    return factories


@dataclass(frozen=True)
class CostEstimate:
    """What a planned run should cost and the most it could cost.

    `expected_usd` is None when there are no earlier sessions to go by.
    `borrowed_models` lists models that had no sessions of their own, so
    their share was priced from another model's token counts and is rough.
    """

    sessions: int
    calls_by_model: Mapping[str, int]
    expected_usd: float | None
    worst_case_usd: float
    borrowed_models: tuple[str, ...]


def mean_usage_by_model(results: Iterable[SessionResult]) -> dict[str, TokenUsage]:
    """Mean token use per call for each model in these sessions, rounded up.

    The key `""` holds the mean over every call, whatever its model. The
    result is empty if the sessions contain no model calls.
    """
    totals: dict[str, list[int]] = {}
    for result in results:
        for event in result.events:
            if event["kind"] != LLM_CALL_EVENT:
                continue
            for key in (event["model"], ""):
                total = totals.setdefault(key, [0, 0, 0, 0, 0])
                total[0] += 1
                total[1] += event["input_tokens"]
                total[2] += event["output_tokens"]
                total[3] += event["cache_read_tokens"]
                total[4] += event["cache_write_tokens"]
    return {
        key: TokenUsage(*(-(-amount // total[0]) for amount in total[1:]))
        for key, total in totals.items()
    }


def estimate_cost(  # noqa: PLR0913 - the last three have defaults
    cell: Cell,
    sessions: int,
    config: SessionConfig,
    reference: Mapping[str, TokenUsage],
    *,
    max_tokens: int = CELL_MAX_TOKENS,
    cache_ttl: CacheTTL = "5m",
    prices: PriceTable | None = None,
) -> CostEstimate:
    """Price `sessions` sessions of `cell`.

    Args:
        cell: The cell to run.
        sessions: How many sessions are planned.
        config: The session config (for the number of ticks and the prompt).
        reference: Mean token use per call from `mean_usage_by_model`.
        max_tokens: Output-token limit per call.
        cache_ttl: Lifetime of the cached system prompt.
        prices: Price table; defaults to the one shipped with the package.
    """
    prices = prices if prices is not None else load_price_table()
    calls_by_model: dict[str, int] = {}
    worst_case = 0.0
    for seat in cell.llm_seats:
        assert seat.persona is not None and seat.model is not None
        calls_per_seat = sessions * seat.calls_per_session(config)
        calls_by_model[seat.model] = calls_by_model.get(seat.model, 0) + calls_per_seat
        if seat.is_learner:
            # Priced with an empty record; a record adds to the prompt.
            system = learner_system_prompt(
                config.asset,
                config,
                (),
                prompts=cell.learner_prompts(),
                role=seat.persona,
                bonus_rate=cell.bonus_rate,
            )
        else:
            system = build_system_prompt(seat.persona, config.asset, config, prompts=cell.prompts())
        prompt_bound = (
            len(system.encode("utf-8")) + USER_MESSAGE_BOUND_BYTES + PROMPT_OVERHEAD_TOKENS
        )
        worst_case += calls_per_seat * prices.worst_case_cost(
            seat.model, prompt_bound, max_tokens, cache_ttl
        )

    expected: float | None = 0.0 if reference or not calls_by_model else None
    borrowed: list[str] = []
    if expected is not None:
        for model, calls in calls_by_model.items():
            if model not in reference:
                borrowed.append(model)
            usage = reference.get(model, reference[""])
            expected += calls * prices.cost(model, usage, cache_ttl)
    return CostEstimate(
        sessions=sessions,
        calls_by_model=calls_by_model,
        expected_usd=expected,
        worst_case_usd=worst_case,
        borrowed_models=tuple(borrowed),
    )


def parse_seeds(text: str) -> list[int]:
    """Parse `0-24` or `0,3,7` (or a mix) into a sorted list of seeds.

    Raises:
        ValueError: If the text is not a list of seeds and ranges.
    """
    seeds: set[int] = set()
    for part in text.split(","):
        first, dash, last = part.strip().partition("-")
        low = int(first)
        high = int(last) if dash else low
        if low < 0 or high < low:
            raise ValueError(f"bad seed range {part!r}")
        seeds.update(range(low, high + 1))
    return sorted(seeds)
