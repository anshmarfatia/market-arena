import json
import math

import pytest

from market_arena.agents import Limit, ZeroIntelligence
from market_arena.asset import AssetParams
from market_arena.persist import (
    FORMAT_VERSION,
    SessionJournal,
    journal_path,
    load_condition,
    load_session,
    relabel_condition,
    run_and_save,
    save_session,
    session_path,
    session_status,
    set_aside_incomplete,
)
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


# ---- journal and incomplete sessions -----------------------------------------


class Crashing:
    """Quotes for two turns, then fails, like a client error mid-session."""

    name = "crashing"

    def __init__(self):
        self.turns = 0

    def act(self, obs):
        self.turns += 1
        if self.turns > 2:
            raise RuntimeError("the model stopped answering")
        return [Limit("buy", 90 + self.turns, 1)]


def read_journal(path):
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def test_on_event_sees_every_event_in_order_as_it_is_logged():
    seen = []
    result = run_session(2, zi_factories(), SessionConfig(n_ticks=5), on_event=seen.append)
    assert seen == result.events
    assert [e["seq"] for e in seen] == list(range(len(seen)))


def test_on_event_does_not_change_the_session():
    plain = run_session(2, zi_factories())
    watched = run_session(2, zi_factories(), on_event=lambda event: None)
    assert plain == watched


def test_run_and_save_matches_run_then_save_and_removes_the_journal(tmp_path):
    result, path = run_and_save(4, zi_factories(), condition="zi-baseline", runs_dir=tmp_path)
    assert path == tmp_path / "zi-baseline" / "seed0004" / "rep00.json"
    assert result == run_session(4, zi_factories(), condition="zi-baseline")
    assert load_session(path) == result
    assert [p.name for p in path.parent.iterdir()] == ["rep00.json"]
    assert json.loads(path.read_text(encoding="utf-8"))["status"] == "complete"
    assert session_status(path) == "complete"


def test_a_session_that_fails_leaves_a_journal_marked_incomplete(tmp_path):
    factories = [lambda seat, rng, params: Crashing()] * 2
    config = SessionConfig(n_ticks=6)
    with pytest.raises(RuntimeError, match="stopped answering"):
        run_and_save(1, factories, config, condition="llm-test", replicate=1, runs_dir=tmp_path)
    path = session_path("llm-test", 1, 1, tmp_path)
    assert not path.exists()
    assert session_status(path) == "incomplete"
    header, *events = read_journal(journal_path(path))
    assert header["status"] == "incomplete"
    assert (header["seed"], header["replicate"], header["condition"]) == (1, 1, "llm-test")
    assert header["config"]["n_ticks"] == 6
    assert [e["kind"] for e in events] == ["order"] * 4  # two turns each before the failure
    assert [e["seq"] for e in events] == [0, 1, 2, 3]


def test_an_incomplete_session_is_rerun_from_the_start_and_its_journal_kept(tmp_path):
    crashing = [lambda seat, rng, params: Crashing()] * 2
    for _ in range(2):
        with pytest.raises(RuntimeError):
            run_and_save(1, crashing, condition="llm-test", runs_dir=tmp_path)
    result, path = run_and_save(1, zi_factories(2), condition="llm-test", runs_dir=tmp_path)
    assert result == run_session(1, zi_factories(2), condition="llm-test")
    assert sorted(p.name for p in path.parent.iterdir()) == [
        "rep00.incomplete-01.jsonl",
        "rep00.incomplete-02.jsonl",
        "rep00.json",
    ]


def test_a_finished_session_is_never_rerun_in_place(tmp_path):
    run_and_save(0, zi_factories(), runs_dir=tmp_path)
    with pytest.raises(FileExistsError, match="finished session"):
        run_and_save(0, zi_factories(), runs_dir=tmp_path)


def test_status_of_a_session_that_never_ran_is_missing(tmp_path):
    path = session_path("zi-baseline", 9, runs_dir=tmp_path)
    assert session_status(path) == "missing"
    assert set_aside_incomplete(path) is None


def test_journal_refuses_to_append_to_an_existing_file(tmp_path):
    path = tmp_path / "rep00.partial.jsonl"
    with SessionJournal(path, {"seed": 0}) as journal:
        journal.write({"seq": 0})
    assert read_journal(path) == [
        {"format": FORMAT_VERSION, "status": "incomplete", "seed": 0},
        {"seq": 0},
    ]
    with pytest.raises(FileExistsError):
        SessionJournal(path, {"seed": 0})


def test_relabel_copies_a_condition_and_changes_only_the_label(tmp_path):
    for seed, replicate in ((0, 0), (0, 1), (3, 0)):
        result = run_session(seed, zi_factories(), condition="old", replicate=replicate)
        save_session(result, session_path("old", seed, replicate, tmp_path))
    assert relabel_condition("old", "old-cash2000", tmp_path) == 3
    before, after = load_condition("old", tmp_path), load_condition("old-cash2000", tmp_path)
    assert [r.condition for r in after] == ["old-cash2000"] * 3
    for source, copy in zip(before, after, strict=True):
        copy.condition = "old"
        assert copy == source


def test_relabel_refuses_an_empty_source_and_an_occupied_destination(tmp_path):
    with pytest.raises(ValueError, match="no finished sessions"):
        relabel_condition("missing", "new", tmp_path)
    save_session(
        run_session(0, zi_factories(), condition="old"), session_path("old", 0, 0, tmp_path)
    )
    relabel_condition("old", "new", tmp_path)
    with pytest.raises(FileExistsError):
        relabel_condition("old", "new", tmp_path)
