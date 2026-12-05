"""Save a finished session to JSON, and load it back exactly.

Raw session logs live under `runs/` (git-ignored), one file per session:

    runs/<condition>/seed0003/rep00.json

A saved file holds everything needed to reproduce or re-analyse a session
without re-running it: the seed, the replicate number, the condition label,
the config, the agent in each seat, the scenario, the full event log,
per-tick prices and final holdings.

While a session runs, `run_and_save` appends each event to a journal next
to where the finished log will go:

    runs/<condition>/seed0003/rep00.partial.jsonl

The journal's first line is a header with `"status": "incomplete"`; every
other line is one event. When the session finishes, the complete log is
written and the journal is deleted. A journal with no finished log beside it
therefore marks a session that did not finish. Such a session is **rerun
from the start, never resumed**: its replies were sampled, so the first half
of one run and the second half of another are not one session. Before the
rerun the old journal is set aside as `rep00.incomplete-01.jsonl`, so the
record of what was paid for is kept. Analyses read only finished logs.

Round-trips are exact. JSON keeps the int/float distinction, Python writes
floats with the shortest repr that reads back to the same double, and the
tuples that JSON turns into lists are rebuilt on load. NaN and infinity are
refused when saving, since standard JSON cannot carry them.

Format history:
    1: result and config stored side by side; no agent names or condition.
    2: config, agent_names and condition are part of the result.
    3: adds `replicate` and `"status": "complete"`; files move from
       `<condition>/session-seed0003.json` to
       `<condition>/seed0003/rep00.json`. Version 2 files still load, as
       replicate 0.
"""

from __future__ import annotations

import json
import os
from dataclasses import asdict, replace
from pathlib import Path
from typing import IO, Any, Literal

from market_arena import __version__
from market_arena.asset import AssetParams, Scenario
from market_arena.session import (
    DEFAULT_CONDITION,
    AgentFactory,
    Event,
    SessionConfig,
    SessionResult,
    run_session,
    validate_condition,
    validate_replicate,
)

SessionStatus = Literal["complete", "incomplete", "missing"]

STATUS_COMPLETE = "complete"
STATUS_INCOMPLETE = "incomplete"
JOURNAL_SUFFIX = ".partial.jsonl"

RUNS_DIR = Path("runs")
FORMAT_VERSION = 3
# Older versions that `load_session` still reads.
_READABLE_VERSIONS = (2, FORMAT_VERSION)


def default_path(result: SessionResult, runs_dir: str | Path = RUNS_DIR) -> Path:
    """Where `save_session` writes `result` when no path is given.

    For example `runs/zi-baseline/seed0003/rep00.json`.
    """
    return session_path(result.condition, result.seed, result.replicate, runs_dir)


def session_path(
    condition: str, seed: int, replicate: int = 0, runs_dir: str | Path = RUNS_DIR
) -> Path:
    """The default log path for a session with this condition, seed and replicate.

    Known before the session is run, so a script can check that the place is
    free before it spends anything.

    Raises:
        ValueError: If `condition` is not a safe directory name or
            `replicate` is negative.
    """
    directory = Path(runs_dir) / validate_condition(condition) / f"seed{seed:04d}"
    return directory / f"rep{validate_replicate(replicate):02d}.json"


def save_session(
    result: SessionResult,
    path: str | Path | None = None,
    *,
    overwrite: bool = False,
) -> Path:
    """Write `result` to JSON and return the path written.

    With no `path`, writes `runs/<condition>/seed<seed>/rep<replicate>.json`. Refuses
    to replace an existing file unless `overwrite=True`, so a rerun cannot
    silently clobber an earlier log.
    """
    path = Path(path) if path is not None else default_path(result)
    if path.exists() and not overwrite:
        raise FileExistsError(f"{path} exists; pass overwrite=True to replace it")
    payload = {
        "format": FORMAT_VERSION,
        "market_arena_version": __version__,
        "status": STATUS_COMPLETE,
        "result": {
            "seed": result.seed,
            "replicate": result.replicate,
            "condition": result.condition,
            "config": asdict(result.config),
            "agent_names": result.agent_names,
            "scenario": asdict(result.scenario),
            "events": result.events,
            "tick_prices": result.tick_prices,
            "cash": result.cash,
            "shares": result.shares,
        },
    }
    text = json.dumps(payload, indent=2, allow_nan=False)
    path.parent.mkdir(parents=True, exist_ok=True)
    # Write to a sibling temp file, then rename, so a crash never leaves a
    # half-written log that looks complete.
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text + "\n", encoding="utf-8")
    os.replace(tmp, path)
    return path


def load_session(path: str | Path) -> SessionResult:
    """Read a file written by `save_session`.

    A version 2 file loads as replicate 0. Raises ValueError for any other
    format version, including version 1, which lacks the agent names and
    condition a `SessionResult` requires.
    """
    payload = json.loads(Path(path).read_text(encoding="utf-8"))
    fmt = payload.get("format")
    if fmt not in _READABLE_VERSIONS:
        raise ValueError(f"unsupported session file format {fmt!r} (can read {_READABLE_VERSIONS})")
    r = payload["result"]
    return SessionResult(
        seed=r["seed"],
        condition=r["condition"],
        config=_config_from_dict(r["config"]),
        agent_names=r["agent_names"],
        scenario=_scenario_from_dict(r["scenario"]),
        events=r["events"],
        tick_prices=r["tick_prices"],
        cash=r["cash"],
        shares=r["shares"],
        replicate=r.get("replicate", 0),
    )


def _config_from_dict(d: dict[str, Any]) -> SessionConfig:
    return SessionConfig(**{**d, "asset": AssetParams(**d["asset"])})


def _scenario_from_dict(d: dict[str, Any]) -> Scenario:
    return Scenario(
        params=AssetParams(**d["params"]),
        payoff=d["payoff"],
        signals=tuple(d["signals"]),
    )


def load_condition(condition: str, runs_dir: str | Path = RUNS_DIR) -> list[SessionResult]:
    """Every finished session saved under a condition, by seed then replicate.

    A condition with no saved sessions gives an empty list.
    """
    directory = Path(runs_dir) / validate_condition(condition)
    return [load_session(path) for path in sorted(directory.glob("seed*/rep*.json"))]


def relabel_condition(old: str, new: str, runs_dir: str | Path = RUNS_DIR) -> int:
    """Copy every finished session of condition `old` to condition `new`.

    Only the condition label changes. Each copy is read back and compared
    with its source before the next one is written. The sessions under
    `old` are left where they are. Returns the number of sessions copied.

    Raises:
        ValueError: If `old` has no finished session.
        FileExistsError: If a session already exists at a destination.
    """
    sources = load_condition(old, runs_dir)
    if not sources:
        raise ValueError(f"no finished sessions under condition {old!r}")
    for source in sources:
        path = session_path(new, source.seed, source.replicate, runs_dir)
        save_session(replace(source, condition=new), path)
        if replace(load_session(path), condition=old) != source:
            raise ValueError(f"{path} does not match its source")  # pragma: no cover
    return len(sources)


def journal_path(path: str | Path) -> Path:
    """Where the journal of the session saved at `path` is kept while it runs."""
    path = Path(path)
    return path.with_name(path.stem + JOURNAL_SUFFIX)


def session_status(path: str | Path) -> SessionStatus:
    """Whether the session saved at `path` finished, was cut short, or never ran."""
    path = Path(path)
    if path.exists():
        return "complete"
    return "incomplete" if journal_path(path).exists() else "missing"


def set_aside_incomplete(path: str | Path) -> Path | None:
    """Rename the journal of an unfinished session so that it can be rerun.

    The journal for `rep00.json` becomes `rep00.incomplete-01.jsonl`, or the
    next free number. Returns the new path, or None if there was no journal.
    """
    path = Path(path)
    journal = journal_path(path)
    if not journal.exists():
        return None
    number = 1
    while (target := path.with_name(f"{path.stem}.incomplete-{number:02d}.jsonl")).exists():
        number += 1
    os.replace(journal, target)
    return target


class SessionJournal:
    """An append-only file of a running session's events, one JSON object per line.

    Args:
        path: The journal file. It must not exist.
        header: Written as the first line, with `"status": "incomplete"`
            added; it identifies the session the events belong to.

    Use as a context manager, and pass `write` as `run_session`'s `on_event`.
    Each event is flushed as it is written, so a crash loses at most the
    event being written.
    """

    def __init__(self, path: Path, header: dict[str, Any]) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        self.path = path
        self._file: IO[str] = path.open("x", encoding="utf-8", newline="\n")
        self.write({"format": FORMAT_VERSION, "status": STATUS_INCOMPLETE, **header})

    def write(self, event: Event) -> None:
        """Append one event and flush it to disk."""
        self._file.write(json.dumps(event, allow_nan=False) + "\n")
        self._file.flush()

    def close(self) -> None:
        """Close the file."""
        self._file.close()

    def __enter__(self) -> SessionJournal:
        """Return the journal."""
        return self

    def __exit__(self, *exc_info: object) -> None:
        """Close the file, whether or not the session finished."""
        self.close()


def run_and_save(  # noqa: PLR0913 - mirrors run_session, plus where to save
    seed: int,
    factories: list[AgentFactory],
    config: SessionConfig | None = None,
    *,
    condition: str = DEFAULT_CONDITION,
    replicate: int = 0,
    runs_dir: str | Path = RUNS_DIR,
) -> tuple[SessionResult, Path]:
    """Run a session, journaling its events as they happen, and save it.

    If an earlier attempt at this session left a journal, it is set aside
    and the session is run again from the start. If the session raises, its
    journal stays on disk as the mark of an incomplete session and the error
    propagates.

    Returns:
        The result and the path of the finished log.

    Raises:
        FileExistsError: If the finished log already exists. Nothing is run.
        ValueError: If `condition` or `replicate` is not valid.
    """
    path = session_path(condition, seed, replicate, runs_dir)
    if path.exists():
        raise FileExistsError(f"{path} exists; a finished session is never rerun in place")
    set_aside_incomplete(path)
    config = config or SessionConfig()
    header = {
        "seed": seed,
        "replicate": replicate,
        "condition": condition,
        "config": asdict(config),
    }
    with SessionJournal(journal_path(path), header) as journal:
        result = run_session(
            seed,
            factories,
            config,
            condition=condition,
            replicate=replicate,
            on_event=journal.write,
        )
    save_session(result, path)
    journal_path(path).unlink()
    return result, path
