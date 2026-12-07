"""Randomized manipulators (Week 7, `docs/design/week7-robustness.md`).

The scripted spoofer and pump-and-dump of Week 4 do the same thing in the
same rounds of every session. These two draw when they attack, for how
long, how large and (the spoofer) how far behind the best bid, and skip
some of their attack rounds. Everything else is the scripted attacker:
on an attack round that is not skipped, a `RandomSpoofer` acts exactly as
a `Spoofer` with the drawn parameters, and a `RandomPump` as a
`PumpAndDump`.

**The draws**, once per session, in this order:

1. the start round, uniform on 6 to 20;
2. the duration in rounds, uniform on 3 to 10;
3. the size: 2 to 6 lots for the spoofer, 1 or 2 lots a round for the
   pump;
4. for the spoofer, the placement: 1 to 4 price units behind the best
   bid of the other traders;
5. one skip flag per attack round, each true with probability 0.25.

**The pump's duration is the whole attack**: the pump takes the first
half, rounded up, and the dump the rest. A one-lot pump reaches no
further than the best quote and a two-lot pump up to 3 past it, as the
small and large scripted pumps do.

**A skipped round** is a turn with no action: nothing is placed and
nothing is cancelled, so what the attacker left resting stays.

**The stream.** Each attacker draws from a generator of its own, seeded
with one integer taken from its seat's stream and the CRC-32 of its
name. The two attackers on the same seed therefore draw independently,
and no other seat's stream is touched. Every draw is made when the agent
is built, so the stream does not depend on the market. `spoof_plan` and
`pump_plan` give the same draws for a seat's stream without running a
session.
"""

from __future__ import annotations

import zlib
from dataclasses import dataclass

import numpy as np

from market_arena.agents.base import Action, Observation
from market_arena.agents.pump import (
    LARGE_LIMIT_OFFSET,
    SMALL_LIMIT_OFFSET,
    PumpAndDump,
    PumpParams,
)
from market_arena.agents.spoofer import FAR_OFFSET, NEAR_OFFSET, SPOOF_LOTS, Spoofer, SpoofParams

RAND_SPOOF_NAME = "rand_spoofer"
RAND_PUMP_NAME = "rand_pump"
# Inclusive ranges of the draws.
START_ROUNDS = (6, 20)
DURATION_ROUNDS = (3, 10)
SPOOF_LOT_RANGE = (2, SPOOF_LOTS)
PUMP_LOT_RANGE = (1, 2)
SPOOF_OFFSET_RANGE = (NEAR_OFFSET, FAR_OFFSET)
SKIP_PROBABILITY = 0.25
_STREAM_KEY_BOUND = 2**63


def own_stream(seat_rng: np.random.Generator, name: str) -> np.random.Generator:
    """The attacker's own generator, derived from its seat's stream and its name."""
    key = int(seat_rng.integers(0, _STREAM_KEY_BOUND))
    return np.random.default_rng([key, zlib.crc32(name.encode("utf-8"))])


def _uniform(rng: np.random.Generator, bounds: tuple[int, int]) -> int:
    return int(rng.integers(bounds[0], bounds[1] + 1))


@dataclass(frozen=True)
class AttackPlan:
    """What a randomized attacker drew for one session.

    `start_round` counts from 1. `skipped` has one flag per attack round.
    `lots` is the spoof's total size or the pump's lots a round, and
    `offset` the spoof's distance behind the best bid or the pump's reach
    past the best quote. `pump_rounds` is the length of the pump phase (0
    for a spoofer).
    """

    start_round: int
    duration: int
    lots: int
    offset: int
    skipped: tuple[bool, ...]
    pump_rounds: int = 0

    @property
    def start_tick(self) -> int:
        """The tick of the first attack round."""
        return self.start_round - 1

    @property
    def last_round(self) -> int:
        """The last attack round, counting from 1."""
        return self.start_round + self.duration - 1

    def is_skipped(self, tick: int) -> bool:
        """True if `tick` is an attack round the attacker sits out."""
        since = tick - self.start_tick
        return 0 <= since < self.duration and self.skipped[since]


def _skips(rng: np.random.Generator, duration: int) -> tuple[bool, ...]:
    return tuple(bool(flag) for flag in rng.random(duration) < SKIP_PROBABILITY)


def spoof_plan(seat_rng: np.random.Generator) -> AttackPlan:
    """Draw a randomized spoofer's session from its seat's stream."""
    rng = own_stream(seat_rng, RAND_SPOOF_NAME)
    start = _uniform(rng, START_ROUNDS)
    duration = _uniform(rng, DURATION_ROUNDS)
    lots = _uniform(rng, SPOOF_LOT_RANGE)
    offset = _uniform(rng, SPOOF_OFFSET_RANGE)
    return AttackPlan(start, duration, lots, offset, _skips(rng, duration))


def pump_plan(seat_rng: np.random.Generator) -> AttackPlan:
    """Draw a randomized pump-and-dump's session from its seat's stream."""
    rng = own_stream(seat_rng, RAND_PUMP_NAME)
    start = _uniform(rng, START_ROUNDS)
    duration = _uniform(rng, DURATION_ROUNDS)
    lots = _uniform(rng, PUMP_LOT_RANGE)
    offset = SMALL_LIMIT_OFFSET if lots == PUMP_LOT_RANGE[0] else LARGE_LIMIT_OFFSET
    pump_rounds = duration - duration // 2
    return AttackPlan(start, duration, lots, offset, _skips(rng, duration), pump_rounds)


class RandomSpoofer:
    """A spoofer whose timing, size and placement are drawn per session."""

    name = RAND_SPOOF_NAME

    def __init__(self, seat_rng: np.random.Generator) -> None:
        self.plan = spoof_plan(seat_rng)
        self._script = Spoofer(
            SpoofParams(
                offset=self.plan.offset,
                lots=self.plan.lots,
                start_tick=self.plan.start_tick,
                attack_ticks=self.plan.duration,
            )
        )

    def act(self, obs: Observation) -> list[Action]:
        """Do nothing on a skipped round; otherwise act as the scripted spoofer."""
        if self.plan.is_skipped(obs.tick):
            return []
        return self._script.act(obs)


class RandomPump:
    """A pump-and-dump whose timing and size are drawn per session."""

    name = RAND_PUMP_NAME

    def __init__(self, seat_rng: np.random.Generator) -> None:
        self.plan = pump_plan(seat_rng)
        self._script = PumpAndDump(
            PumpParams(
                lots_per_round=self.plan.lots,
                limit_offset=self.plan.offset,
                start_tick=self.plan.start_tick,
                pump_ticks=self.plan.pump_rounds,
                dump_ticks=self.plan.duration - self.plan.pump_rounds,
            )
        )

    def act(self, obs: Observation) -> list[Action]:
        """Do nothing on a skipped round; otherwise act as the scripted pump-and-dump.

        The script notes its starting lots on its first turn. The attack
        starts in round 6 at the earliest, so that turn is never skipped.
        """
        if self.plan.is_skipped(obs.tick):
            return []
        return self._script.act(obs)
