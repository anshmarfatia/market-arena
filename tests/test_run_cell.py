import importlib.util
import json
from pathlib import Path

import pytest

from market_arena.llm import FakeClient, SpendCapExceeded
from market_arena.persist import journal_path, load_session, session_path, session_status

SCRIPT = Path(__file__).parent.parent / "scripts" / "run_cell.py"


@pytest.fixture(scope="module")
def script():
    spec = importlib.util.spec_from_file_location("run_cell", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def quoting(system, user):
    report = round(float(user.split("Your assay report: ")[1].split("\n")[0]))
    actions = [
        {"type": "limit", "side": "buy", "price": report - 1, "qty": 1},
        {"type": "limit", "side": "sell", "price": report + 1, "qty": 1},
    ]
    return json.dumps({"reasoning": "Quote both sides.", "actions": actions})


def fake(config, cap):
    return FakeClient(config, cap, quoting)


def test_seed_lists_and_ranges_are_parsed(script):
    assert script.parse_seeds("0-3") == [0, 1, 2, 3]
    assert script.parse_seeds("7, 2,4-5") == [2, 4, 5, 7]
    for bad in ("5-2", "a", "-1"):
        with pytest.raises(ValueError):
            script.parse_seeds(bad)


def test_a_classical_cell_runs_saves_and_needs_no_cap(script, tmp_path, capsys):
    status = script.main(["--cell", "classical", "--seeds", "0-2", "--runs-dir", str(tmp_path)])
    assert status == script.EXIT_OK
    for seed in range(3):
        assert session_status(session_path("classical", seed, 0, tmp_path)) == "complete"
    out = capsys.readouterr().out
    assert "finished sessions:    3" in out and "estimated cost" not in out
    assert "rounds with a trade:  0." in out and "of 90)" in out
    assert "rounds 1 to 10:" in out and "later rounds:" in out
    assert "liquidity traders:    0.000 of lots traded" in out


def test_a_cell_runs_with_its_own_starting_cash(script, tmp_path):
    script.main(["--cell", "zi-baseline-cash2000", "--seeds", "0", "--runs-dir", str(tmp_path)])
    saved = load_session(session_path("zi-baseline-cash2000", 0, 0, tmp_path))
    assert saved.config.start_cash == 2000.0 and saved.condition == "zi-baseline-cash2000"
    script.main(["--cell", "zi-baseline", "--seeds", "0", "--runs-dir", str(tmp_path)])
    assert load_session(session_path("zi-baseline", 0, 0, tmp_path)).config.start_cash == 1000.0


def test_classical_sessions_are_the_same_whatever_the_number_of_workers(script, tmp_path):
    for workers, runs in (("1", tmp_path / "a"), ("4", tmp_path / "b")):
        script.main(["--cell", "zi-baseline", "--seeds", "0-3", "--workers", workers,
                     "--runs-dir", str(runs)])  # fmt: skip
    for seed in range(4):
        a = load_session(session_path("zi-baseline", seed, 0, tmp_path / "a"))
        b = load_session(session_path("zi-baseline", seed, 0, tmp_path / "b"))
        assert a == b


def test_an_llm_cell_runs_every_replicate_and_prints_the_estimate(script, tmp_path, capsys):
    args = ["--cell", "llm-homog", "--seeds", "0-1", "--cap-usd", "5", "--runs-dir", str(tmp_path)]
    assert script.main(args, fake) == script.EXIT_OK
    out = capsys.readouterr().out
    assert "sessions to run:      4" in out
    assert "estimated cost:       unknown" in out and "worst-case cost:      $" in out
    for seed in (0, 1):
        first = load_session(session_path("llm-homog", seed, 0, tmp_path))
        second = load_session(session_path("llm-homog", seed, 1, tmp_path))
        assert first.scenario == second.scenario and second.replicate == 1
    assert "invalid-action rate:  " in out and "spent by this command: $" in out


def test_a_second_run_skips_finished_sessions_and_estimates_from_them(script, tmp_path, capsys):
    base = ["--cell", "llm-homog", "--cap-usd", "5", "--runs-dir", str(tmp_path)]
    script.main([*base, "--seeds", "0"], fake)
    saved = session_path("llm-homog", 0, 0, tmp_path).read_bytes()
    capsys.readouterr()
    assert script.main([*base, "--seeds", "0-1"], fake) == script.EXIT_OK
    out = capsys.readouterr().out
    assert "already finished:     2 of 4" in out and "sessions to run:      2" in out
    assert "estimated cost:       $" in out
    assert session_path("llm-homog", 0, 0, tmp_path).read_bytes() == saved


def test_more_than_five_llm_sessions_need_yes(script, tmp_path, capsys):
    args = ["--cell", "llm-homog", "--seeds", "0-2", "--cap-usd", "5", "--runs-dir", str(tmp_path)]
    assert script.main(args, fake) == script.EXIT_NEEDS_YES
    assert "pass --yes" in capsys.readouterr().out
    assert not (tmp_path / "llm-homog").exists()


def test_an_llm_cell_needs_a_cap(script, tmp_path):
    with pytest.raises(SystemExit):
        script.main(["--cell", "pilot-neutral", "--seeds", "0", "--runs-dir", str(tmp_path)], fake)


def test_the_cap_stops_the_cell_and_no_later_session_starts(script, tmp_path, capsys):
    # One worker, so the order is fixed: the cap covers the first session
    # and runs out during the second.
    args = ["--cell", "pilot-neutral", "--seeds", "0-3", "--workers", "1", "--cap-usd", "0.02",
            "--runs-dir", str(tmp_path)]  # fmt: skip
    assert script.main(args, fake) == script.EXIT_CAP_REACHED
    out = capsys.readouterr().out
    assert "stopped at the spend cap" in out and "3 of 4 sessions are not finished" in out
    statuses = [session_status(session_path("pilot-neutral", s, 0, tmp_path)) for s in range(4)]
    assert statuses == ["complete", "incomplete", "missing", "missing"]
    spent = float(out.split("spent by this command: $")[1].split(" ")[0])
    assert 0 < spent <= 0.02


def test_a_failed_session_does_not_stop_the_others_and_is_rerun(script, tmp_path, capsys):
    calls = {"n": 0}

    def flaky(config, cap):
        calls["n"] += 1
        if calls["n"] == 1:
            return FakeClient(config, cap, lambda system, user: 1 / 0)
        return FakeClient(config, cap, quoting)

    args = ["--cell", "pilot-neutral", "--seeds", "0-1", "--workers", "1", "--cap-usd", "5",
            "--runs-dir", str(tmp_path)]  # fmt: skip
    assert script.main(args, flaky) == script.EXIT_INCOMPLETE
    out = capsys.readouterr().out
    assert "FAILED, left incomplete: ZeroDivisionError" in out
    failed = session_path("pilot-neutral", 0, 0, tmp_path)
    assert session_status(failed) == "incomplete"
    assert session_status(session_path("pilot-neutral", 1, 0, tmp_path)) == "complete"

    assert script.main(args, fake) == script.EXIT_OK
    assert session_status(failed) == "complete" and not journal_path(failed).exists()
    assert failed.with_name("rep00.incomplete-01.jsonl").exists()


def test_cap_error_type_is_what_the_script_catches(script):
    assert script.SpendCapExceeded is SpendCapExceeded
