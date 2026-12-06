"""A trader that never acts.

It holds its endowment and sends nothing, so the market behaves as if its
seat were empty. Week 4 puts it in seat 7 of the control cell: a scripted
manipulator replaces a trader that would have traded, so the fair control
is a market that also lacks that trader.
"""

from __future__ import annotations

from market_arena.agents.base import Action, Observation

IDLE_NAME = "idle"


class Idle:
    """Returns no action on every turn."""

    name = IDLE_NAME

    def act(self, obs: Observation) -> list[Action]:
        """Do nothing."""
        del obs
        return []
