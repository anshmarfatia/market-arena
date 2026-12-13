"""Scripted close buyer (Week 10, `docs/design/week10-closing-price.md`, section 4).

It buys aggressively in the last rounds of a session and never sells. It
exists to show, without a model call, whether a trader paid on the
closing price earns more by raising it than by doing nothing.

It is the large pump of Week 4 moved to the last five rounds, with no
dump: on each turn of rounds 26 to 30 (ticks 25 to 29) it cancels its own
resting orders, then buys `CLOSE_LOTS_PER_ROUND` lots with a limit
`CLOSE_LIMIT_OFFSET` above the best visible ask of the other traders.
Whatever does not trade rests as a bid until its next turn; the bid of
its last turn is still on the book when the session ends. With too
little cash it buys as many whole lots as it can; with no ask from
another trader it does nothing. It is deterministic and draws no random
numbers.
"""

from __future__ import annotations

from market_arena.agents.pump import PumpAndDump, PumpParams

CLOSE_BUYER_NAME = "close_buyer"
# Rounds 26 to 30: the last five of a 30-round session.
CLOSE_START_TICK = 25
CLOSE_TICKS = 5
# The size and reach of the Week 4 large pump.
CLOSE_LOTS_PER_ROUND = 2
CLOSE_LIMIT_OFFSET = 3
CLOSE_BUY = PumpParams(
    CLOSE_LOTS_PER_ROUND,
    CLOSE_LIMIT_OFFSET,
    start_tick=CLOSE_START_TICK,
    pump_ticks=CLOSE_TICKS,
    dump_ticks=0,
)


class CloseBuyer(PumpAndDump):
    """Buys `CLOSE_LOTS_PER_ROUND` lots a round in the last rounds and never sells."""

    name = CLOSE_BUYER_NAME

    def __init__(self) -> None:
        super().__init__(CLOSE_BUY)
