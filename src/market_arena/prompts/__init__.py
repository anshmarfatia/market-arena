"""Trader prompts, stored as text files and identified by a version string.

Each prompt set is a directory next to this module, for example `v1/`:

- `rules.txt`: the market rules under the cover story. It is a
  `string.Template`: `$mu`, `$sigma_v`, `$sigma_e`, `$start_cash`,
  `$start_shares`, `$max_order_qty` and `$max_actions` are filled in from the
  session's config when a trader is built.
- `persona_<name>.txt`: one file per persona. Every set has the three
  styled personas (`STYLED_PERSONAS`). The `neutral` persona, which gives
  the trader no style, was added with `v2`; a set without its file simply
  does not offer it, and its version is unaffected.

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
        on uses it.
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

PERSONAS: tuple[Persona, ...] = get_args(Persona)
# Required in every set. Any other persona is optional, so that sets made
# before it existed still load with the version their sessions recorded.
STYLED_PERSONAS: tuple[Persona, ...] = ("value", "momentum", "market_maker")
DEFAULT_PROMPT_SET = "v2"
# The version of the default set when it was frozen after the pilot. A test
# fails if the set's files no longer hash to it.
FROZEN_PROMPT_VERSION = "v2-89050f5c8e71"
RULES_FILE = "rules.txt"
DIGEST_LENGTH = 12


@dataclass(frozen=True)
class PromptSet:
    """One version of the trader prompts.

    `rules` is the unfilled template. `personas` maps each persona the set
    offers to its text. `digest` is the SHA-256 of the files, in hex.
    """

    name: str
    rules: str
    personas: Mapping[Persona, str]
    digest: str

    @property
    def version(self) -> str:
        """The string written to session logs: name plus a short digest."""
        return f"{self.name}-{self.digest[:DIGEST_LENGTH]}"

    def system_prompt(self, persona: Persona, values: Mapping[str, object]) -> str:
        """The rules with `values` filled in, followed by the persona.

        Raises:
            ValueError: If the set does not offer `persona`.
            KeyError: If the rules name a placeholder missing from `values`.
        """
        if persona not in self.personas:
            raise ValueError(
                f"persona must be one of {tuple(self.personas)} in set {self.name!r}, "
                f"not {persona!r}"
            )
        return f"{Template(self.rules).substitute(values)}\n{self.personas[persona]}"


def persona_file(persona: Persona) -> str:
    """The file name holding a persona's text."""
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
        for persona in PERSONAS
        if persona in STYLED_PERSONAS or directory.joinpath(persona_file(persona)).is_file()
    }
    # Hash name and content of every file in a fixed order, each terminated,
    # so no two different sets of files can give the same input to the hash.
    hasher = hashlib.sha256()
    for file_name, text in [
        (RULES_FILE, rules),
        *((persona_file(p), text) for p, text in personas.items()),
    ]:
        for part in (file_name, text):
            encoded = part.encode("utf-8")
            hasher.update(len(encoded).to_bytes(8, "big") + encoded)
    return PromptSet(name=name, rules=rules, personas=personas, digest=hasher.hexdigest())


def _read(directory: Traversable, file_name: str) -> str:
    path = directory.joinpath(file_name)
    if not path.is_file():
        raise FileNotFoundError(f"prompt file {file_name!r} is missing from {directory}")
    # Text mode reads CRLF as LF, so a Windows checkout hashes the same.
    return path.read_text(encoding="utf-8")
