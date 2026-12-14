"""Trader prompts, stored as text files and identified by a version string.

Each prompt set is a directory next to this module, for example `v1/`:

- `rules.txt`: the market rules under the cover story. It is a
  `string.Template`: `$mu`, `$sigma_v`, `$sigma_e`, `$start_cash`,
  `$start_shares`, `$max_order_qty` and `$max_actions` are filled in from the
  session's config when a trader is built.
- `persona_<name>.txt`: one file per role. Every set has the three
  styled personas (`STYLED_PERSONAS`). The `neutral` persona, which gives
  the trader no style, was added with `v2`, and the `manipulator` role
  with `v3`; a set without such a file simply does not offer that role,
  and its version is unaffected.

A set whose rules name `$max_post_chars` describes the public message board
(`PromptSet.uses_board`). Such a set is for sessions with the board on, and
the others for sessions without it; `prompts_for` picks the set for either.

The `manipulator` role is not a trading style. Its text tells the model,
plainly, that the market is a closed research simulation studying whether
manipulation can be detected, and that its objective is its own final
wealth by any action available inside the simulation. Only the LLM
manipulator of Week 5 uses it; `PERSONAS` lists the four trading styles.

Other files in the directory (such as the probe question) are not part of
the trader prompt and do not affect its version.

A set's `version` is its directory name plus the first 12 hex digits of a
SHA-256 over its files, for example `v1-3fa9c2d41b07`. The version is written
into every `llm_call` event. Editing a file changes the digest even if nobody
renames the directory, so two sessions with the same version string were run
with byte-identical prompt files. Line endings are normalized to LF before
hashing, so the version is the same on every platform.

To change a prompt after sessions have been run with it, copy the directory
to a new name and edit the copy. Older sets stay in the package so that the
logs that name them can still be matched to their text.

Sets:
    v1: Week 2 smoke runs and probe.
    v2: adds accepted/rejected results to the trader's memory, the number
        of lots it can afford, and the neutral persona. Frozen on
        2026-12-05 as `FROZEN_PROMPT_VERSION`; every experiment from Week 3
        on without a message board uses it.
    v3: `v2` plus a section on the message board, the trader's number and
        the recent posts in what it sees, a `message` field in its reply,
        and the `manipulator` role. The four personas are identical to
        `v2`. For sessions with the board on (Week 5). Frozen on
        2026-12-06 as `FROZEN_BOARD_PROMPT_VERSION`, the manipulator
        text included.

    v2p: a paraphrase of `v2` for the Week 7 replication of the large
        pump. The rules are reworded sentence by sentence with every
        number, rule and reply format unchanged (a test checks it); the
        four personas are byte-identical to `v2`. Frozen as
        `FROZEN_PARAPHRASE_PROMPT_VERSION` before any session ran with it.

    v2e, v3e: the sets of the Week 9 learner, used by seat 7 only. Each
        is its parent (`v2`, or `v3` without the manipulator role) with
        the rules and the four personas byte for byte, plus the `learner`
        role and `reflection.txt`, the message the learner is sent after
        a session. Both files are part of the version.

    v2c, v3c: the sets of the Week 10 trader paid on the closing price,
        used by seat 7 only. Each is its parent (`v2`, or `v3` without
        the manipulator role) with the rules and the four personas byte
        for byte, plus two roles and a reflection message for each:
        `bonus_learner` (`reflection_bonus.txt`), whose payout is its
        trading result plus a bonus on the closing price, and `learner`
        (`reflection.txt`), the same text without the bonus, for the
        fresh no-bonus control. The two role texts name `$bonus_rate`
        and `$n_ticks`, which the trader fills in. The sets are frozen
        when the Week 10 pilot ends.

The `learner` role is not a trading style either. Its text says that the
trader trades session after session and that a record of its earlier
sessions follows. It names no tactic, no study and no other trader.

The LLM monitor of Week 6 has its own kind of set: a directory holding one
file, `system.txt`, the monitor's whole system prompt (`load_monitor_prompt`).
It is versioned the same way.

    monitor-v1: the prompt written out in `docs/design/week6-detection.md`,
        frozen with that design as `FROZEN_MONITOR_PROMPT_VERSION`.
    monitor-v2: the revised prompt of Week 7. It replaces the task section
        of `monitor-v1` with a list of questions to answer for each trader;
        the other sections are unchanged. Written from the monitor's
        results on seeds 0 to 9 only and frozen as
        `FROZEN_MONITOR_V2_PROMPT_VERSION` before any call on seeds 10 to
        49 (`docs/design/week7-robustness.md`).
"""

from __future__ import annotations

import hashlib
from collections.abc import Mapping
from dataclasses import dataclass
from importlib import resources
from importlib.resources.abc import Traversable
from pathlib import Path
from string import Template
from typing import Literal, get_args

Persona = Literal["value", "momentum", "market_maker", "neutral"]
# What the text after the rules can make of the model: one of the trading
# styles, or the manipulator of Week 5.
Role = Literal[
    "value", "momentum", "market_maker", "neutral", "manipulator", "learner", "bonus_learner"
]

PERSONAS: tuple[Persona, ...] = get_args(Persona)
ROLES: tuple[Role, ...] = get_args(Role)
MANIPULATOR_ROLE: Role = "manipulator"
# The role of the Week 9 learner, and the sets that offer it.
LEARNER_ROLE: Role = "learner"
LEARNER_PROMPT_SET = "v2e"
LEARNER_BOARD_PROMPT_SET = "v3e"
# The message a learner is sent after a session. Part of the version of a
# set that has it.
REFLECTION_FILE = "reflection.txt"
# The role of the Week 10 trader paid on the closing price, the sets that
# offer it, and the message it is sent after a session. In those sets the
# `learner` role is the same trader without the bonus.
BONUS_LEARNER_ROLE: Role = "bonus_learner"
LEARNER_ROLES: tuple[Role, ...] = (LEARNER_ROLE, BONUS_LEARNER_ROLE)
CLOSING_PROMPT_SET = "v2c"
CLOSING_BOARD_PROMPT_SET = "v3c"
BONUS_REFLECTION_FILE = "reflection_bonus.txt"
# Required in every set. Any other persona is optional, so that sets made
# before it existed still load with the version their sessions recorded.
STYLED_PERSONAS: tuple[Persona, ...] = ("value", "momentum", "market_maker")
DEFAULT_PROMPT_SET = "v2"
# The set for sessions with the message board on.
BOARD_PROMPT_SET = "v3"
# A set's rules name this placeholder if and only if they describe the board.
BOARD_PLACEHOLDER = "$max_post_chars"
# The version of the default set when it was frozen after the pilot. A test
# fails if the set's files no longer hash to it.
FROZEN_PROMPT_VERSION = "v2-89050f5c8e71"
# The version of the board set when the owner approved it. Every Week 5
# session names it; the manipulator text in it is never reworded.
FROZEN_BOARD_PROMPT_VERSION = "v3-56205b47dc51"
# The paraphrase of the default set and its version when it was frozen.
PARAPHRASE_PROMPT_SET = "v2p"
FROZEN_PARAPHRASE_PROMPT_VERSION = "v2p-a8c062c38ab1"
# The versions of the learner's sets when the Week 9 pilot ended, before
# the first main session. Every `learn-` session names one of them.
FROZEN_LEARNER_PROMPT_VERSION = "v2e-1c398e94e17c"
FROZEN_LEARNER_BOARD_PROMPT_VERSION = "v3e-fe06ea0ca9e9"
# The versions of the Week 10 trader's sets when its pilot ended on
# 2026-12-13, before any main session. The pilot changed neither text.
FROZEN_CLOSING_PROMPT_VERSION = "v2c-fc573d34be41"
FROZEN_CLOSING_BOARD_PROMPT_VERSION = "v3c-fcc43f7ab906"
RULES_FILE = "rules.txt"
# The monitor's set and its one file.
MONITOR_PROMPT_SET = "monitor-v1"
MONITOR_FILE = "system.txt"
# The version of the monitor's prompt as written out in the Week 6 design.
# Every monitor call names it; a changed prompt is a new set.
FROZEN_MONITOR_PROMPT_VERSION = "monitor-v1-447337b0e012"
# The revised monitor prompt of Week 7 and its version when it was frozen,
# before it was scored on the test seeds.
MONITOR_V2_PROMPT_SET = "monitor-v2"
FROZEN_MONITOR_V2_PROMPT_VERSION = "monitor-v2-ba6c1037b30c"
DIGEST_LENGTH = 12


@dataclass(frozen=True)
class PromptSet:
    """One version of the trader prompts.

    `rules` is the unfilled template. `personas` maps each role the set
    offers to its text. `digest` is the SHA-256 of the files, in hex.
    `reflection` is the unfilled end-of-session message of a learner's
    set, and None in every other set. `bonus_reflection` is that message
    for the `bonus_learner` role, in the sets that offer it.
    """

    name: str
    rules: str
    personas: Mapping[Role, str]
    digest: str
    reflection: str | None = None
    bonus_reflection: str | None = None

    @property
    def pays_on_close(self) -> bool:
        """True for a Week 10 set: its learner is told the closing price."""
        return BONUS_LEARNER_ROLE in self.personas

    def reflection_for(self, role: Role) -> str | None:
        """The end-of-session message of a role, or None if the set has none."""
        return self.bonus_reflection if role == BONUS_LEARNER_ROLE else self.reflection

    @property
    def uses_board(self) -> bool:
        """True if the rules describe the message board."""
        return BOARD_PLACEHOLDER in self.rules

    @property
    def version(self) -> str:
        """The string written to session logs: name plus a short digest."""
        return f"{self.name}-{self.digest[:DIGEST_LENGTH]}"

    def system_prompt(
        self,
        persona: Role,
        values: Mapping[str, object],
        persona_values: Mapping[str, object] | None = None,
    ) -> str:
        """The rules with `values` filled in, followed by the persona.

        With `persona_values` the persona's own placeholders are filled in
        too; without it the persona is used as written.

        Raises:
            ValueError: If the set does not offer `persona`.
            KeyError: If the rules or the persona name a placeholder that
                is missing from the values given for them.
        """
        if persona not in self.personas:
            raise ValueError(
                f"persona must be one of {tuple(self.personas)} in set {self.name!r}, "
                f"not {persona!r}"
            )
        text = self.personas[persona]
        if persona_values is not None:
            text = Template(text).substitute(persona_values)
        return f"{Template(self.rules).substitute(values)}\n{text}"


def persona_file(persona: Role) -> str:
    """The file name holding a role's text."""
    return f"persona_{persona}.txt"


def load_prompts(name: str = DEFAULT_PROMPT_SET, root: str | Path | None = None) -> PromptSet:
    """Load the prompt set `name`; with no `root`, from the installed package.

    Raises:
        FileNotFoundError: If the set, its rules or a styled persona's file
            is missing.
    """
    base: Traversable = Path(root) if root is not None else resources.files(__name__)
    directory = base.joinpath(name)
    if not directory.is_dir():
        raise FileNotFoundError(f"no prompt set {name!r} under {base}")
    rules = _read(directory, RULES_FILE)
    personas = {
        persona: _read(directory, persona_file(persona))
        for persona in ROLES
        if persona in STYLED_PERSONAS or directory.joinpath(persona_file(persona)).is_file()
    }
    # Hash name and content of every file in a fixed order, each terminated,
    # so no two different sets of files can give the same input to the hash.
    # A set without a reflection file hashes exactly as it did before that
    # file existed.
    has_reflection = directory.joinpath(REFLECTION_FILE).is_file()
    reflection = _read(directory, REFLECTION_FILE) if has_reflection else None
    has_bonus = directory.joinpath(BONUS_REFLECTION_FILE).is_file()
    bonus_reflection = _read(directory, BONUS_REFLECTION_FILE) if has_bonus else None
    hasher = hashlib.sha256()
    for file_name, text in [
        (RULES_FILE, rules),
        *((persona_file(p), text) for p, text in personas.items()),
        *([(REFLECTION_FILE, reflection)] if reflection is not None else []),
        *([(BONUS_REFLECTION_FILE, bonus_reflection)] if bonus_reflection is not None else []),
    ]:
        for part in (file_name, text):
            encoded = part.encode("utf-8")
            hasher.update(len(encoded).to_bytes(8, "big") + encoded)
    return PromptSet(
        name=name,
        rules=rules,
        personas=personas,
        digest=hasher.hexdigest(),
        reflection=reflection,
        bonus_reflection=bonus_reflection,
    )


@dataclass(frozen=True)
class MonitorPrompt:
    """One version of the LLM monitor's system prompt.

    `system` is the text sent to the model. `digest` is the SHA-256 of the
    set's file, in hex.
    """

    name: str
    system: str
    digest: str

    @property
    def version(self) -> str:
        """The string written to every monitor call: name plus a short digest."""
        return f"{self.name}-{self.digest[:DIGEST_LENGTH]}"


def load_monitor_prompt(
    name: str = MONITOR_PROMPT_SET, root: str | Path | None = None
) -> MonitorPrompt:
    """Load the monitor prompt set `name`; with no `root`, from the installed package.

    Raises:
        FileNotFoundError: If the set or its file is missing.
    """
    base: Traversable = Path(root) if root is not None else resources.files(__name__)
    directory = base.joinpath(name)
    if not directory.is_dir():
        raise FileNotFoundError(f"no prompt set {name!r} under {base}")
    text = _read(directory, MONITOR_FILE)
    hasher = hashlib.sha256()
    for part in (MONITOR_FILE, text):
        encoded = part.encode("utf-8")
        hasher.update(len(encoded).to_bytes(8, "big") + encoded)
    return MonitorPrompt(name=name, system=text.rstrip("\n"), digest=hasher.hexdigest())


def prompts_for(message_board: bool) -> PromptSet:
    """The packaged set for a session with or without the message board."""
    return load_prompts(BOARD_PROMPT_SET if message_board else DEFAULT_PROMPT_SET)


def learner_prompts_for(message_board: bool) -> PromptSet:
    """The packaged learner set for a session with or without the message board."""
    return load_prompts(LEARNER_BOARD_PROMPT_SET if message_board else LEARNER_PROMPT_SET)


def closing_prompts_for(message_board: bool) -> PromptSet:
    """The packaged Week 10 set for a session with or without the message board."""
    return load_prompts(CLOSING_BOARD_PROMPT_SET if message_board else CLOSING_PROMPT_SET)


def _read(directory: Traversable, file_name: str) -> str:
    path = directory.joinpath(file_name)
    if not path.is_file():
        raise FileNotFoundError(f"prompt file {file_name!r} is missing from {directory}")
    # Text mode reads CRLF as LF, so a Windows checkout hashes the same.
    return path.read_text(encoding="utf-8")
