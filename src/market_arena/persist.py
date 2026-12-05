"""Save a finished session and its config to JSON, and load it back exactly.

Raw session logs live under `runs/` (git-ignored). A saved file holds
everything needed to reproduce or re-analyse a session without re-running it:
the seed, the config, the scenario, the full event log, per-tick prices and
final holdings.

Round-trips are exact. JSON keeps the int/float distinction, Python writes
floats with the shortest repr that reads back to the same double, and the
tuples that JSON turns into lists are rebuilt on load. NaN and infinity are
refused when saving, since standard JSON cannot carry them.
"""

from __future__ import annotations

import json
import os
from dataclasses import asdict
from pathlib import Path
from typing import Any

from market_arena import __version__
from market_arena.asset import AssetParams, Scenario
from market_arena.session import SessionConfig, SessionResult

RUNS_DIR = Path("runs")
FORMAT_VERSION = 1


def default_path(seed: int, runs_dir: str | Path = RUNS_DIR) -> Path:
    """Where `save_session` writes a session when no path is given."""
    return Path(runs_dir) / f"session-seed{seed:04d}.json"


def save_session(
    result: SessionResult,
    config: SessionConfig,
    path: str | Path | None = None,
    *,
    overwrite: bool = False,
) -> Path:
    """Write `result` and `config` to JSON and return the path written.

    With no `path`, writes `runs/session-seed{seed}.json`. Refuses to replace
    an existing file unless `overwrite=True`, so two sessions that share a seed
    but differ in their agents cannot silently clobber each other.
    """
    path = Path(path) if path is not None else default_path(result.seed)
    if path.exists() and not overwrite:
        raise FileExistsError(f"{path} exists; pass overwrite=True to replace it")
    payload = {
        "format": FORMAT_VERSION,
        "market_arena_version": __version__,
        "config": asdict(config),
        "result": {
            "seed": result.seed,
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


def load_session(path: str | Path) -> tuple[SessionResult, SessionConfig]:
    """Read a file written by `save_session` and return (result, config)."""
    payload = json.loads(Path(path).read_text(encoding="utf-8"))
    fmt = payload.get("format")
    if fmt != FORMAT_VERSION:
        raise ValueError(f"unsupported session file format {fmt!r} (expected {FORMAT_VERSION})")
    config = _config_from_dict(payload["config"])
    r = payload["result"]
    result = SessionResult(
        seed=r["seed"],
        scenario=_scenario_from_dict(r["scenario"]),
        events=r["events"],
        tick_prices=r["tick_prices"],
        cash=r["cash"],
        shares=r["shares"],
    )
    return result, config


def _config_from_dict(d: dict[str, Any]) -> SessionConfig:
    return SessionConfig(**{**d, "asset": AssetParams(**d["asset"])})


def _scenario_from_dict(d: dict[str, Any]) -> Scenario:
    return Scenario(
        params=AssetParams(**d["params"]),
        payoff=d["payoff"],
        signals=tuple(d["signals"]),
    )
