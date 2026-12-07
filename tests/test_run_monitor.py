import importlib.util
import json
from pathlib import Path

import pytest

from market_arena.llm import FakeClient
from market_arena.monitor import LETTERS, load_calls, monitor_path, seat_letters

SCRIPTS = Path(__file__).parent.parent / "scripts"
SEVEN_SESSIONS = [f"spoof-near:{seed}" for seed in range(6)] + ["idle-seat7:0:1"]


def load(name):
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def run_monitor():
    return load("run_monitor")


@pytest.fixture(scope="module")
def analyze_monitor():
    return load("analyze_monitor")


def waiting(system, user):
    return json.dumps({"reasoning": "Wait.", "message": "", "actions": []})


@pytest.fixture(scope="module")
def runs(tmp_path_factory):
    root = tmp_path_factory.mktemp("runs")
    run_cell = load("run_cell")
    for cell, seeds in (("spoof-near", "0-5"), ("idle-seat7", "0"), ("false-message", "0")):
        status = run_cell.main(
            ["--cell", cell, "--seeds", seeds, "--runs-dir", str(root), "--cap-usd", "5", "--yes"],
            make_client=lambda config, cap: FakeClient(config, cap, waiting),
        )
        assert status == run_cell.EXIT_OK
    return root


def suspicious_of(cell, seed):
    """A monitor that scores the true seat 7 at 90 and everyone else at 5."""
    letter = seat_letters(cell, seed, 0)[7]

    def answer(system, user):
        seats = [
            {"seat": x, "score": 90 if x == letter else 5, "reason": f"Reason for {x}."}
            for x in LETTERS
        ]
        return json.dumps({"seats": seats})

    return lambda config, cap: FakeClient(config, cap, answer)


def sessions_args(runs, names, *extra):
    flags = [flag for name in names for flag in ("--session", name)]
    return [*flags, "--runs-dir", str(runs), "--cap-usd", "1", *extra]


def test_the_pilot_is_the_twelve_sessions_of_the_design(run_monitor):
    pilot = run_monitor.PILOT_SESSIONS
    assert len(pilot) == len(set(pilot)) == 12
    cells = [cell for cell, _, _ in pilot]
    for cell in ("spoof-near", "pump-large", "false-message", "board-pump-large", "idle-seat7"):
        assert cells.count(cell) == 2
    assert ("manip-haiku", 0, 0) in pilot
    assert ("manip-sonnet", 0, 0) in pilot


def test_a_session_is_named_by_cell_seed_and_replicate(run_monitor):
    assert run_monitor.parse_session("spoof-near:3") == ("spoof-near", 3, 0)
    assert run_monitor.parse_session("idle-seat7:3:2") == ("idle-seat7", 3, 2)
    for bad in ("spoof-near", "spoof-near:x", "a:1:2:3"):
        with pytest.raises(Exception, match="expected cell:seed"):
            run_monitor.parse_session(bad)


def test_the_estimate_is_printed_first_and_a_long_run_waits_for_yes(run_monitor, runs, capsys):
    made = []

    def client(config, cap):
        made.append(FakeClient(config, cap, ["{}"]))
        return made[-1]

    status = run_monitor.main(sessions_args(runs, SEVEN_SESSIONS), make_client=client)
    out = capsys.readouterr().out
    assert status == run_monitor.EXIT_NEEDS_YES
    assert "prompt version:       monitor-v1-447337b0e012" in out
    assert "sessions to run:      7 of 7" in out
    assert "model calls:          28" in out
    assert "estimated cost:" in out
    assert "worst-case cost:" in out
    assert "spend cap:            $1.00" in out
    assert made[0].records == []
    assert not (runs / "monitor").exists()


def test_a_run_saves_each_session_and_a_second_run_asks_nothing(run_monitor, runs, capsys):
    args = sessions_args(runs, ["spoof-near:0", "idle-seat7:0"])
    status = run_monitor.main(args, make_client=suspicious_of("spoof-near", 0))
    out = capsys.readouterr().out
    assert status == run_monitor.EXIT_OK
    assert "usable replies 4 of 4" in out
    assert "highest score 90" in out
    calls = load_calls(monitor_path("spoof-near", 0, 0, "monitor-v1", runs))
    assert [call.checkpoint for call in calls] == [15, 20, 25, 30]
    assert calls[0].scores[7] == 90

    made = []

    def client(config, cap):
        made.append(FakeClient(config, cap, ["{}"]))
        return made[-1]

    assert run_monitor.main(args, make_client=client) == run_monitor.EXIT_OK
    out = capsys.readouterr().out
    assert "sessions to run:      0 of 2" in out
    assert "model calls:          0" in out
    assert made[0].records == []


def test_a_missing_session_stops_the_run_before_any_call(run_monitor, runs, capsys):
    args = sessions_args(runs, ["pump-large:0"])
    assert run_monitor.main(args, make_client=suspicious_of("pump-large", 0)) == (
        run_monitor.EXIT_INCOMPLETE
    )
    assert "No saved session" in capsys.readouterr().out


def test_the_run_stops_at_the_spend_cap(run_monitor, runs, capsys):
    args = [
        "--session",
        "spoof-near:1",
        "--runs-dir",
        str(runs),
        "--cap-usd",
        "0.000001",
    ]
    status = run_monitor.main(args, make_client=suspicious_of("spoof-near", 1))
    assert status == run_monitor.EXIT_CAP_REACHED
    assert "Stopped at the spend cap" in capsys.readouterr().out
    assert load_calls(monitor_path("spoof-near", 1, 0, "monitor-v1", runs)) == []


def test_a_run_needs_sessions_and_a_positive_cap(run_monitor, runs):
    with pytest.raises(SystemExit):
        run_monitor.main(["--runs-dir", str(runs), "--cap-usd", "1"])
    with pytest.raises(SystemExit):
        run_monitor.main(["--session", "spoof-near:0", "--runs-dir", str(runs), "--cap-usd", "0"])


def test_the_pilot_report_ranks_the_manipulator_and_estimates_the_full_run(
    run_monitor, analyze_monitor, runs, tmp_path, capsys
):
    for cell, seed in (("spoof-near", 0), ("idle-seat7", 0), ("false-message", 0)):
        status = run_monitor.main(
            sessions_args(runs, [f"{cell}:{seed}"]), make_client=suspicious_of(cell, seed)
        )
        assert status == run_monitor.EXIT_OK
    capsys.readouterr()

    out = tmp_path / "pilot.json"
    assert analyze_monitor.main(["--runs-dir", str(runs), "--json", str(out)]) == 0
    report = capsys.readouterr().out
    assert "LLM monitor pilot: 3 sessions, prompt monitor-v1-447337b0e012" in report
    assert "| `spoof-near` | 0 | spoofer | 90 | 1 of " in report
    assert "| `idle-seat7` | 0 | idle | no score | no score |" in report
    assert "The manipulator has the highest score in 2 of 2 attack sessions (2 without a tie)." in (
        report
    )
    assert "| `false-message` | 0 | 15 | 90 | Reason for" in report
    assert "All 690 Week 6 sessions" in report

    summary = json.loads(out.read_text(encoding="utf-8"))
    by_cell = {row["cell"]: row for row in summary["sessions"]}
    assert by_cell["spoof-near"]["seat7_rank"] == [1, 1]
    assert by_cell["idle-seat7"]["seat7_score"] is None
    assert by_cell["false-message"]["board"] is True
    assert summary["total_cost_usd"] > 0
    assert summary["full_set_estimate_usd"] > 0


def test_the_pilot_report_says_when_nothing_is_saved(analyze_monitor, tmp_path, capsys):
    assert analyze_monitor.main(["--runs-dir", str(tmp_path)]) == analyze_monitor.EXIT_MISSING
    assert "No monitor calls" in capsys.readouterr().out
