"""Save a finished session to JSON, and load it back exactly.

Raw session logs live under `runs/` (git-ignored), one file per session:

    runs/<condition>/seed0003/rep00.json

A saved file holds everything needed to reproduce or re-analyse a session
without re-running it: the seed, the replicate number, the condition label,
the config, the agent in each seat, the scenario, the full event log,
per-tick prices and final holdings.

Round-trips are exact. JSON keeps the int/float distinction, Python writes
floats with the shortest repr that reads back to the same double, and the
tuples that JSON turns into lists are rebuilt on load. NaN and infinity are
refused when saving, since standard JSON cannot carry them.

Format history:
    1: result and config stored side by side; no agent names or condition.
    2: config, agent_names and condition are part of the result.
    3: adds `replicate`; files move from `<condition>/session-seed0003.json`
       to `<condition>/seed0003/rep00.json`. Version 2 files still load, as
       replicate 0.
"""

from __future__ import annotations

import json
import os
from dataclasses import asdict
from pathlib import Path
from typing import Any

from market_arena import __version__
from market_arena.asset import AssetParams, Scenario
from market_arena.session import (
    SessionConfig,
    SessionResult,
    validate_condition,
    validate_replicate,
)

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
