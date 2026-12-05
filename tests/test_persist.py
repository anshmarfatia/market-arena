import json
import math

import pytest

from market_arena.agents import ZeroIntelligence
from market_arena.asset import AssetParams
from market_arena.persist import FORMAT_VERSION, load_session, save_session
from market_arena.session import SessionConfig, run_session


class Silent:
    name = "silent"

    def act(self, obs):
        return []


def zi_factories(n=8):
    return [lambda seat, rng, params: ZeroIntelligence(rng, params)] * n


@pytest.mark.parametrize("seed", [0, 1, 7, 123])
def test_save_then_load_round_trips_exactly(tmp_path, seed):
    result = run_session(seed, zi_factories(), condition="zi-baseline")

    loaded = load_session(save_session(result, tmp_path / "s.json"))

    assert loaded == result
    # Exact, not approximate: every float survives bit for bit.
    assert [x.hex() for x in loaded.scenario.signals] == [x.hex() for x in result.scenario.signals]
    assert loaded.scenario.payoff.hex() == result.scenario.payoff.hex()
    assert loaded.scenario.benchmark == result.scenario.benchmark
    assert loaded.wealth == result.wealth
    assert isinstance(loaded.scenario.signals, tuple)


def test_round_trip_keeps_config_names_and_condition(tmp_path):
    config = SessionConfig(
        n_ticks=5,
        start_cash=777.5,
        start_shares=3,
        max_order_qty=2,
        asset=AssetParams(mu=50.0, sigma_v=7.5, sigma_e=3.25),
    )
    factories = zi_factories(3)
    factories[2] = lambda s, r, p: Silent()
    result = run_session(4, factories, config, condition="mixed_v1.2")

    loaded = load_session(save_session(result, tmp_path / "s.json"))

    assert loaded == result
    assert loaded.config == config
    assert loaded.agent_names == ["zi", "zi", "silent"]
    assert loaded.condition == "mixed_v1.2"


def test_ticks_without_trades_stay_none(tmp_path):
    result = run_session(0, [lambda s, r, p: Silent()] * 2, SessionConfig(n_ticks=3))
    loaded = load_session(save_session(result, tmp_path / "s.json"))
    assert loaded.tick_prices == [None, None, None]
    assert loaded == result


def test_loaded_result_is_enough_to_reproduce_the_session(tmp_path):
    result = run_session(5, zi_factories(), SessionConfig(n_ticks=10), condition="zi-baseline")
    loaded = load_session(save_session(result, tmp_path / "s.json"))
    rerun = run_session(loaded.seed, zi_factories(), loaded.config, condition=loaded.condition)
    assert rerun == loaded


def test_saving_is_byte_deterministic(tmp_path):
    a = save_session(run_session(2, zi_factories()), tmp_path / "a.json")
    b = save_session(run_session(2, zi_factories()), tmp_path / "b.json")
    assert a.read_bytes() == b.read_bytes()


def test_default_path_is_under_runs_and_the_condition(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    result = run_session(3, zi_factories(), SessionConfig(n_ticks=2), condition="zi-baseline")
    path = save_session(result)
    assert path.as_posix() == "runs/zi-baseline/seed0003/rep00.json"
    assert (tmp_path / path).is_file()
    assert not list((tmp_path / "runs").rglob("*.tmp"))


def test_default_condition_is_unlabeled(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    result = run_session(3, zi_factories(), SessionConfig(n_ticks=2))
    assert result.condition == "unlabeled"
    assert save_session(result).as_posix() == "runs/unlabeled/seed0003/rep00.json"


def test_same_seed_in_two_conditions_does_not_collide(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    config = SessionConfig(n_ticks=2)
    control = run_session(0, zi_factories(), config, condition="control")
    attack = run_session(0, zi_factories(), config, condition="attack")
    assert save_session(control) != save_session(attack)


@pytest.mark.parametrize("bad", ["", ".", "..", "a/b", "a\\b", "../up", "has space", "-lead"])
def test_unsafe_condition_is_refused_before_the_session_runs(bad):
    with pytest.raises(ValueError, match="condition"):
        run_session(0, zi_factories(), condition=bad)


def test_default_path_rechecks_the_condition(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    result = run_session(0, zi_factories(), SessionConfig(n_ticks=2))
    result.condition = "../escape"
    with pytest.raises(ValueError, match="condition"):
        save_session(result)
    assert not (tmp_path / "runs").exists()


def test_condition_does_not_change_the_session():
    a = run_session(6, zi_factories(), condition="a")
    b = run_session(6, zi_factories(), condition="b")
    assert a.events == b.events
    assert a.scenario == b.scenario


def test_refuses_to_overwrite_unless_asked(tmp_path):
    config = SessionConfig(n_ticks=2)
    first = run_session(0, zi_factories(), config)
    second = run_session(1, zi_factories(), config)
    path = save_session(first, tmp_path / "s.json")
    with pytest.raises(FileExistsError):
        save_session(second, path)
    assert load_session(path) == first
    save_session(second, path, overwrite=True)
    assert load_session(path) == second


@pytest.mark.parametrize("fmt", [1, FORMAT_VERSION + 1, None])
def test_rejects_other_format_versions(tmp_path, fmt):
    path = save_session(run_session(0, zi_factories(), SessionConfig(n_ticks=2)), tmp_path / "s")
    payload = json.loads(path.read_text(encoding="utf-8"))
    payload["format"] = fmt
    path.write_text(json.dumps(payload), encoding="utf-8")
    with pytest.raises(ValueError, match="format"):
        load_session(path)


def test_refuses_nan(tmp_path):
    result = run_session(0, zi_factories(), SessionConfig(n_ticks=2))
    result.cash[0] = math.nan
    with pytest.raises(ValueError):
        save_session(result, tmp_path / "s.json")
    assert not list(tmp_path.iterdir())


def test_replicate_round_trips_and_sets_the_path(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    result = run_session(3, [lambda seat, rng, params: Silent()] * 2, replicate=7)
    path = save_session(result)
    assert path.as_posix() == "runs/unlabeled/seed0003/rep07.json"
    assert load_session(path) == result
    assert load_session(path).replicate == 7


def test_replicates_of_one_seed_do_not_collide_and_share_the_scenario(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    factories = [lambda seat, rng, params: Silent()] * 2
    first = run_session(3, factories, replicate=0)
    second = run_session(3, factories, replicate=1)
    assert save_session(first) != save_session(second)
    assert first.scenario == second.scenario
    assert first.events == second.events


@pytest.mark.parametrize("bad", [-1, 1.0, True])
def test_a_bad_replicate_is_refused_before_the_session_runs(bad):
    with pytest.raises(ValueError, match="replicate"):
        run_session(0, [lambda seat, rng, params: Silent()] * 2, replicate=bad)


def test_a_version_2_file_loads_as_replicate_zero(tmp_path):
    result = run_session(1, [lambda seat, rng, params: Silent()] * 2)
    path = save_session(result, tmp_path / "old.json")
    payload = json.loads(path.read_text(encoding="utf-8"))
    payload["format"] = 2
    del payload["result"]["replicate"]
    path.write_text(json.dumps(payload), encoding="utf-8")
    assert load_session(path) == result
