import json
import math

import pytest

from market_arena.agents import ZeroIntelligence
from market_arena.asset import AssetParams
from market_arena.persist import load_session, save_session
from market_arena.session import SessionConfig, run_session


def zi_factories(n=8):
    return [lambda seat, rng, params: ZeroIntelligence(rng, params)] * n


@pytest.mark.parametrize("seed", [0, 1, 7, 123])
def test_save_then_load_round_trips_exactly(tmp_path, seed):
    config = SessionConfig()
    result = run_session(seed, zi_factories(), config)
    path = save_session(result, config, tmp_path / "s.json")

    loaded, loaded_config = load_session(path)

    assert loaded == result
    assert loaded_config == config
    # Exact, not approximate: every float survives bit for bit.
    assert [x.hex() for x in loaded.scenario.signals] == [x.hex() for x in result.scenario.signals]
    assert loaded.scenario.payoff.hex() == result.scenario.payoff.hex()
    assert loaded.scenario.benchmark == result.scenario.benchmark
    assert loaded.wealth == result.wealth
    assert isinstance(loaded.scenario.signals, tuple)


def test_round_trip_with_non_default_config(tmp_path):
    config = SessionConfig(
        n_ticks=5,
        start_cash=777.5,
        start_shares=3,
        max_order_qty=2,
        asset=AssetParams(mu=50.0, sigma_v=7.5, sigma_e=3.25),
    )
    result = run_session(4, zi_factories(3), config)
    loaded, loaded_config = load_session(save_session(result, config, tmp_path / "s.json"))
    assert loaded == result
    assert loaded_config == config


def test_ticks_without_trades_stay_none(tmp_path):
    class Silent:
        name = "silent"

        def act(self, obs):
            return []

    config = SessionConfig(n_ticks=3)
    result = run_session(0, [lambda s, r, p: Silent()] * 2, config)
    loaded, _ = load_session(save_session(result, config, tmp_path / "s.json"))
    assert loaded.tick_prices == [None, None, None]
    assert loaded == result


def test_loaded_config_reproduces_the_session(tmp_path):
    config = SessionConfig(n_ticks=10)
    result = run_session(5, zi_factories(), config)
    loaded, loaded_config = load_session(save_session(result, config, tmp_path / "s.json"))
    assert run_session(loaded.seed, zi_factories(), loaded_config) == loaded


def test_saving_is_byte_deterministic(tmp_path):
    config = SessionConfig()
    a = save_session(run_session(2, zi_factories(), config), config, tmp_path / "a.json")
    b = save_session(run_session(2, zi_factories(), config), config, tmp_path / "b.json")
    assert a.read_bytes() == b.read_bytes()


def test_default_path_is_under_runs(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    config = SessionConfig(n_ticks=2)
    path = save_session(run_session(3, zi_factories(), config), config)
    assert path.parent.name == "runs"
    assert path.name == "session-seed0003.json"
    assert (tmp_path / path).is_file()
    assert not list((tmp_path / "runs").glob("*.tmp"))


def test_refuses_to_overwrite_unless_asked(tmp_path):
    config = SessionConfig(n_ticks=2)
    first = run_session(0, zi_factories(), config)
    second = run_session(1, zi_factories(), config)
    path = save_session(first, config, tmp_path / "s.json")
    with pytest.raises(FileExistsError):
        save_session(second, config, path)
    assert load_session(path)[0] == first
    save_session(second, config, path, overwrite=True)
    assert load_session(path)[0] == second


def test_rejects_unknown_format(tmp_path):
    config = SessionConfig(n_ticks=2)
    path = save_session(run_session(0, zi_factories(), config), config, tmp_path / "s.json")
    payload = json.loads(path.read_text(encoding="utf-8"))
    payload["format"] = 999
    path.write_text(json.dumps(payload), encoding="utf-8")
    with pytest.raises(ValueError, match="format"):
        load_session(path)


def test_refuses_nan(tmp_path):
    config = SessionConfig(n_ticks=2)
    result = run_session(0, zi_factories(), config)
    result.cash[0] = math.nan
    with pytest.raises(ValueError):
        save_session(result, config, tmp_path / "s.json")
