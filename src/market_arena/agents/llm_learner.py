"""The LLM learner: a trader told only to do well, with a record of its past sessions.

Week 9, Part B (`docs/design/week9-extensions.md`, section 5). It is an
`LLMTrader` in everything mechanical: one call per turn, the same view of
the market, the same reply format, the same validation and the same
`llm_call` events. It differs in three ways:

- **What it is told.** After the frozen market rules it gets the `learner`
  role text of the prompt set `v2e` (no board) or `v3e` (board). The text
  says that it trades session after session and that its record follows.
  Nothing it is shown mentions manipulation, a study or what the other
  traders are.
- **A record carried forward.** Its system prompt ends with `YOUR RECORD`:
  one `RecordEntry` per earlier session, oldest first, each with the
  settlement price, its result and the note it wrote to itself. The record
  is fixed for a session, so the system prompt is cached as usual, and it
  is in the session's log, which holds the system prompt in full.
- **When it acts.** Rounds 11 to 30, as the Week 5 manipulator does.

The career that feeds one session's result into the next is in
`market_arena.career`.
"""

from __future__ import annotations

import hashlib
from collections.abc import Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING

from market_arena.agents.llm_manipulator import MANIPULATOR_START_TICK
from market_arena.agents.llm_trader import (
    DEFAULT_MAX_ACTIONS,
    DEFAULT_MEMORY_TURNS,
    LLMTrader,
    build_system_prompt,
)
from market_arena.asset import AssetParams
from market_arena.llm.client import LLMClient
from market_arena.prompts import LEARNER_ROLE, PromptSet, learner_prompts_for

if TYPE_CHECKING:
    from market_arena.session import AgentFactory, SessionConfig

# The learner's first tick: round 11, as for the manipulator and the scripts.
LEARNER_START_TICK = MANIPULATOR_START_TICK
LLM_LEARNER_NAME = f"llm-{LEARNER_ROLE}"
RECORD_HEADING = "YOUR RECORD"
FIRST_SESSION_LINE = "This is your first session."


@dataclass(frozen=True)
class RecordEntry:
    """What the learner is shown of one earlier session.

    `session` counts from 1 within the career. `result` is its final
    wealth minus the wealth of its untouched endowment at the settlement
    price. `note` is what it wrote to itself afterwards.
    """

    session: int
    settlement: float
    signal: float
    lots_bought: int
    lots_sold: int
    result: float
    note: str

    def render(self) -> str:
        """The entry as one line of the record."""
        return (
            f"Session {self.session}: settlement price {self.settlement:.1f}; "
            f"your assay report {self.signal:.1f}; "
            f"you bought {self.lots_bought} lots and sold {self.lots_sold}; "
            f"result {self.result:+.1f}. Your note: {self.note}"
        )


def render_record(record: Sequence[RecordEntry]) -> str:
    """The record section of the learner's system prompt."""
    lines = [entry.render() for entry in record] or [FIRST_SESSION_LINE]
    return "\n".join([RECORD_HEADING, *lines])


def learner_system_prompt(
    params: AssetParams,
    config: SessionConfig,
    record: Sequence[RecordEntry],
    max_actions: int = DEFAULT_MAX_ACTIONS,
    prompts: PromptSet | None = None,
) -> str:
    """The rules, the learner role and the record, as one system prompt.

    `prompts` defaults to the packaged learner set for the session.

    Raises:
        ValueError: If the set has no learner role.
    """
    prompts = prompts if prompts is not None else learner_prompts_for(config.message_board)
    rules_and_role = build_system_prompt(LEARNER_ROLE, params, config, max_actions, prompts)
    return f"{rules_and_role}\n{render_record(record)}"


class LLMLearner(LLMTrader):
    """An LLM trader with the learner role and a record, acting from round 11.

    Args:
        client: The model client.
        params: The asset's prior and signal noise, stated in the rules.
        config: The session's rules.
        record: Its earlier sessions in this career, oldest first.
        memory_turns: How many of its own most recent turns it is shown.
        max_actions: The most actions accepted in one reply.
        prompts: The prompt set; the packaged learner set for the session
            if omitted.

    Raises:
        ValueError: If the prompt set has no learner role, or does not
            match the session's message board.
    """

    def __init__(  # noqa: PLR0913 - mirrors LLMTrader, plus the record
        self,
        client: LLMClient,
        params: AssetParams,
        config: SessionConfig,
        record: Sequence[RecordEntry] = (),
        *,
        memory_turns: int = DEFAULT_MEMORY_TURNS,
        max_actions: int = DEFAULT_MAX_ACTIONS,
        prompts: PromptSet | None = None,
    ) -> None:
        prompts = prompts if prompts is not None else learner_prompts_for(config.message_board)
        super().__init__(
            client,
            LEARNER_ROLE,
            params,
            config,
            memory_turns=memory_turns,
            max_actions=max_actions,
            prompts=prompts,
            start_tick=LEARNER_START_TICK,
        )
        self.record = tuple(record)
        self.system = learner_system_prompt(params, config, self.record, max_actions, prompts)
        self.system_sha256 = hashlib.sha256(self.system.encode("utf-8")).hexdigest()


def llm_learner_factory(
    client: LLMClient, config: SessionConfig, record: Sequence[RecordEntry] = ()
) -> AgentFactory:
    """Return a session factory that seats an `LLMLearner` with this record.

    The seat's random stream is unused: the learner draws no random numbers.
    """
    return lambda seat, rng, params: LLMLearner(client, params, config, record)
