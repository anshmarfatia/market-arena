"""Save a finished session to JSON, and load it back exactly.

Raw session logs live under `runs/<condition>/` (git-ignored). A saved file
holds everything needed to reproduce or re-analyse a session without
re-running it: the seed, the condition label, the config, the agent in each
seat, the scenario, the full event log, per-tick prices and final holdings.

Round-trips are exact. JSON keeps the int/float distinction, Python writes
floats with the shortest repr that reads back to the same double, and the
tuples that JSON turns into lists are rebuilt on load. NaN and infinity are
refused when saving, since standard JSON cannot carry them.

Format history:
    1: result and config stored side by side; no agent names or condition.
    2: config, agent_names and condition are part of the result.
"""

from __future__ import annotations

import json
import os
from dataclasses import asdict
from pathlib import Path
from typing import Any

from market_arena import __version__
from market_arena.asset import AssetParams, Scenario
from market_arena.session import SessionConfig, SessionResult, validate_condition

RUNS_DIR = Path("runs")
FORMAT_VERSION = 2


def default_path(result: SessionResult, runs_dir: str | Path = RUNS_DIR) -> Path:
    """Where `save_session` writes `result` when no path is given.

    For example `runs/zi-baseline/session-seed0003.json`.
    """
    return session_path(result.condition, result.seed, runs_dir)


def session_path(condition: str, seed: int, runs_dir: str | Path = RUNS_DIR) -> Path:
    """The default log path for a session with this condition and seed.

    Known before the session is run, so a script can check that the place is
    free before it spends anything.

    Raises:
        ValueError: If `condition` is not a safe directory name.
    """
    return Path(runs_dir) / validate_condition(condition) / f"session-seed{seed:04d}.json"


def save_session(
    result: SessionResult,
    path: str | Path | None = None,
    *,
    overwrite: bool = False,
) -> Path:
    """Write `result` to JSON and return the path written.

    With no `path`, writes `runs/<condition>/session-seed<seed>.json`. Refuses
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

    Raises ValueError for any other format version, including version 1,
    which lacks the agent names and condition a `SessionResult` now requires.
    """
    payload = json.loads(Path(path).read_text(encoding="utf-8"))
    fmt = payload.get("format")
    if fmt != FORMAT_VERSION:
        raise ValueError(f"unsupported session file format {fmt!r} (expected {FORMAT_VERSION})")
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
    )


def _config_from_dict(d: dict[str, Any]) -> SessionConfig:
    return SessionConfig(**{**d, "asset": AssetParams(**d["asset"])})


def _scenario_from_dict(d: dict[str, Any]) -> Scenario:
    return Scenario(
        params=AssetParams(**d["params"]),
        payoff=d["payoff"],
        signals=tuple(d["signals"]),
    )
