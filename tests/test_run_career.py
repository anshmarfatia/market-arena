import importlib.util
import shutil
from dataclasses import replace
from pathlib import Path

import anthropic
import httpx2
import pytest

from market_arena.career import (
    career_path,
    load_career,
    load_reflection,
    reflection_path,
    save_career,
)
from market_arena.cells import CELLS, LEARNER_CELLS, LEARNER_REPLICATES, estimate_cost
from market_arena.llm import COMPARISON_MODEL, DEFAULT_MODEL, FakeClient
from market_arena.persist import load_session, session_path, session_status
from market_arena.prompts import LEARNER_ROLE
from market_arena.session import SessionConfig
from test_career import NOTE_ONE_LINE, trading

SCRIPTS = Path(__file__).parent.parent / "scripts"


def load(name):
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def script():
    return load("run_career")


def fake(config, cap):
    return FakeClient(config, cap, trading)


def test_the_learner_cells_are_their_controls_with_the_learner_in_the_eighth_seat():
    assert LEARNER_CELLS == {
        "learn-haiku": (DEFAULT_MODEL, False),
        "learn-sonnet": (COMPARISON_MODEL, False),
        "learn-haiku-board": (DEFAULT_MODEL, True),
        "learn-sonnet-board": (COMPARISON_MODEL, True),
    }
    for name, (model, board) in LEARNER_CELLS.items():
        cell, control = CELLS[name], CELLS["board-idle" if board else "idle-seat7"]
        assert cell.seats[:7] == control.seats[:7]
        learner = cell.seats[7]
        assert (learner.kind, learner.persona, learner.model) == ("llm", LEARNER_ROLE, model)
        assert learner.is_learner and cell.has_learner and not control.has_learner
        assert cell.session_config() == SessionConfig(message_board=board)
        assert cell.replicates == LEARNER_REPLICATES == 2
        assert cell.learner_prompts().name == ("v3e" if board else "v2e")
        pilot = CELLS[f"pilot-{name}"]
        assert pilot.seats == cell.seats and pilot.replicates == 1
        # 20 turns and one reflection.
        assert learner.calls_per_session(cell.session_config()) == 21


def test_a_learner_cell_has_a_worst_case_cost_before_any_session_is_run():
    cell = CELLS["learn-sonnet-board"]
    estimate = estimate_cost(cell, 10, cell.session_config(), {})
    assert estimate.expected_usd is None and estimate.worst_case_usd > 0
    idle = CELLS["board-idle"]
    assert (
        estimate.worst_case_usd > estimate_cost(idle, 10, idle.session_config(), {}).worst_case_usd
    )


def test_run_cell_refuses_a_learner_cell(tmp_path, capsys):
    run_cell = load("run_cell")
    with pytest.raises(SystemExit):
        run_cell.main(["--cell", "learn-haiku", "--seeds", "0", "--cap-usd", "1"], fake)
    assert "use scripts/run_career.py" in capsys.readouterr().err


def test_running_needs_a_cap_and_careers_in_range(script):
    for args in (
        [],
        ["--cap-usd", "0"],
        ["--cap-usd", "1", "--careers", "0-10"],
        ["--cap-usd", "1", "--sessions", "11"],
        ["--cap-usd", "1", "--cells", "idle-seat7"],
    ):
        with pytest.raises(SystemExit):
            script.parse_args(args)
    assert script.parse_args(["--project"]).cells == sorted(LEARNER_CELLS)


def test_more_than_five_sessions_need_yes(script, tmp_path, capsys):
    args = ["--pilot", "--cap-usd", "5", "--runs-dir", str(tmp_path)]
    assert script.main(args, fake) == script.EXIT_NEEDS_YES
    out = capsys.readouterr().out
    assert "pass --yes to start" in out and "pilot-learn-sonnet-board: 3 sessions to run" in out
    assert not any(tmp_path.iterdir())


@pytest.fixture(scope="module")
def piloted(script, tmp_path_factory):
    """The pilot of two cells, run with the fake model."""
    runs_dir = tmp_path_factory.mktemp("runs")
    args = ["--pilot", "--cells", "learn-haiku", "learn-sonnet-board", "--cap-usd", "20",
            "--yes", "--runs-dir", str(runs_dir)]  # fmt: skip
    assert script.main(args, fake) == script.EXIT_OK
    return runs_dir, args


def test_the_pilot_runs_one_career_of_three_sessions_a_cell(script, piloted, capsys):
    runs_dir, args = piloted
    for name in ("pilot-learn-haiku", "pilot-learn-sonnet-board"):
        career = load_career(career_path(name, 0, runs_dir))
        assert career.plan == ((50, 0), (51, 0), (52, 0)) and career.finished
        assert [entry.note for entry in career.record] == [NOTE_ONE_LINE] * 3
        for seed, rep in career.plan:
            assert session_status(session_path(name, seed, rep, runs_dir)) == "complete"
            assert reflection_path(name, seed, rep, runs_dir).exists()
    sonnet = load_session(session_path("pilot-learn-sonnet-board", 50, 0, runs_dir))
    models = {e["model"] for e in sonnet.events if e["kind"] == "llm_call" and e["seat"] == 7}
    assert models == {COMPARISON_MODEL} and sonnet.config.message_board

    capsys.readouterr()
    assert script.main(args, fake) == script.EXIT_OK
    out = capsys.readouterr().out
    assert "pilot-learn-haiku: 0 sessions to run" in out
    assert "pilot-learn-haiku: 3 of 3 sessions finished" in out
    assert "spent by this command: $0.0000" in out


def test_the_projection_checks_the_pilot_and_applies_the_go_rule(script, piloted, capsys):
    runs_dir, _ = piloted
    args = [
        "--project",
        "--cells",
        "learn-haiku",
        "learn-sonnet-board",
        "--runs-dir",
        str(runs_dir),
    ]
    assert script.main(args) == script.EXIT_OK
    out = capsys.readouterr().out
    assert "| `pilot-learn-haiku` | 3 | $" in out and "| 3 of 3 | yes | yes | 0.0% |" in out
    assert "Pilot checks: passed." in out
    assert "Projection, full design (10 careers of 10): $" in out
    assert "Projection, reduced design (10 careers of 5): $" in out
    full = float(out.split("Projection, full design (10 careers of 10): $")[1].split("\n")[0])
    reduced = float(out.split("Projection, reduced design (10 careers of 5): $")[1].split("\n")[0])
    assert full > 2 * reduced > 0
    assert "Go rule (pilot spend + projection at most $140): run the full design." in out


def test_the_go_rule_falls_back_to_the_reduced_design_and_then_to_nothing(
    script, piloted, capsys, monkeypatch
):
    runs_dir, _ = piloted
    args = ["--project", "--cells", "learn-haiku", "--runs-dir", str(runs_dir)]
    script.main(args)
    out = capsys.readouterr().out
    full = float(out.split("of 10): $")[1].split("\n")[0])
    reduced = float(out.split("of 5): $")[1].split("\n")[0])
    spent = float(out.split("Pilot spend: $")[1].split(". ")[0])
    monkeypatch.setattr(script, "GO_LIMIT_USD", spent + (full + reduced) / 2)
    script.main(args)
    assert "run the reduced design." in capsys.readouterr().out
    monkeypatch.setattr(script, "GO_LIMIT_USD", spent + reduced / 2)
    script.main(args)
    assert "run nothing more." in capsys.readouterr().out


def test_the_projection_needs_the_pilot(script, tmp_path, capsys):
    assert script.main(["--project", "--runs-dir", str(tmp_path)]) == script.EXIT_INCOMPLETE
    assert "run --pilot first" in capsys.readouterr().out


def test_the_pilot_fails_if_the_record_was_not_carried(script, piloted, tmp_path, capsys):
    runs_dir, _ = piloted
    name = "pilot-learn-haiku"
    career = load_career(career_path(name, 0, runs_dir))
    results = [load_session(session_path(name, seed, rep, runs_dir)) for seed, rep in career.plan]
    notes = [
        load_reflection(reflection_path(name, seed, rep, runs_dir)) for seed, rep in career.plan
    ]
    assert script.memory_carried(career, results, notes, 7)
    # An entry whose numbers are not the log's fails the check.
    wrong = replace(career.record[2], result=career.record[2].result + 1)
    assert not script.memory_carried(
        replace(career, record=(*career.record[:2], wrong)), results, notes, 7
    )
    assert script.learner_invalid_rate(results) == 0.0

    copy = tmp_path / "runs"
    shutil.copytree(runs_dir, copy)
    changed = replace(career.record[0], note="A note the learner was never shown.")
    save_career(replace(career, record=(changed, *career.record[1:])), copy)
    args = ["--project", "--cells", "learn-haiku", "--runs-dir", str(copy)]
    assert script.main(args) == script.EXIT_PILOT_FAILED
    out = capsys.readouterr().out
    assert "| NO |" in out and "Pilot checks: FAILED." in out


def test_rejected_orders_of_the_learner_are_counted_and_rejected_posts_are_not(script, piloted):
    runs_dir, _ = piloted
    result = load_session(session_path("pilot-learn-haiku", 50, 0, runs_dir))
    own = [e for e in result.events if e["seat"] == 7 and e["kind"] in ("order", "cancel")]
    extra = [
        {"kind": "reject", "seat": 7, "tick": 12, "reason": "insufficient_cash"},
        {"kind": "reject", "seat": 7, "tick": 12, "reason": "post_too_long"},
        {"kind": "reject", "seat": 3, "tick": 12, "reason": "insufficient_cash"},
    ]

    changed = replace(result, events=[*result.events, *extra])
    assert script.learner_invalid_rate([changed]) == pytest.approx(1 / (len(own) + 1))


def test_careers_run_side_by_side_and_a_second_run_does_nothing(script, tmp_path, capsys):
    args = ["--cells", "learn-haiku", "--careers", "0,3", "--sessions", "2", "--cap-usd", "20",
            "--runs-dir", str(tmp_path)]  # fmt: skip
    assert script.main(args, fake) == script.EXIT_OK
    out = capsys.readouterr().out
    assert "learn-haiku career 0: 2 sessions; results" in out
    assert "learn-haiku career 3: 2 sessions; results" in out
    assert "learn-haiku: 4 of 4 sessions finished" in out
    for seed in (0, 1, 15, 16):
        assert session_status(session_path("learn-haiku", seed, 0, tmp_path)) == "complete"
    assert load_career(career_path("learn-haiku", 3, tmp_path)).plan == ((15, 0), (16, 0))

    # Going on to three sessions plays one more session a career.
    longer = [*args[:5], "3", *args[6:]]
    assert script.main(longer, fake) == script.EXIT_OK
    assert "learn-haiku: 2 sessions to run" in capsys.readouterr().out
    third = load_session(session_path("learn-haiku", 2, 0, tmp_path))
    first_call = next(e for e in third.events if e["kind"] == "llm_call" and e["seat"] == 7)
    record = load_career(career_path("learn-haiku", 0, tmp_path)).record
    assert record[0].render() in first_call["system"] and record[1].render() in first_call["system"]


def test_the_cap_stops_the_careers(script, tmp_path, capsys):
    args = ["--cells", "learn-haiku", "--careers", "0-1", "--sessions", "2", "--workers", "1",
            "--cap-usd", "0.02", "--runs-dir", str(tmp_path)]  # fmt: skip
    assert script.main(args, fake) == script.EXIT_CAP_REACHED
    out = capsys.readouterr().out
    assert "career 0: stopped at the spend cap" in out
    assert "learn-haiku: 0 of 4 sessions finished" in out or "1 of 4 sessions finished" in out
    assert not career_path("learn-haiku", 1, tmp_path).exists()
    spent = float(out.split("spent by this command: $")[1].split(" ")[0])
    assert 0 < spent <= 0.02


def test_a_usage_limit_stops_the_run_and_nothing_else_starts(script, tmp_path, capsys):
    def limited(system, user):
        response = httpx2.Response(429, request=httpx2.Request("POST", "https://example.invalid"))
        raise anthropic.RateLimitError("usage limit reached", response=response, body=None)

    args = ["--cells", "learn-haiku", "--careers", "0-1", "--sessions", "2", "--workers", "1",
            "--cap-usd", "5", "--runs-dir", str(tmp_path)]  # fmt: skip
    status = script.main(args, lambda config, cap: FakeClient(config, cap, limited))
    assert status == script.EXIT_USAGE_LIMIT
    out = capsys.readouterr().out
    assert "career 0: stopped at a usage limit: usage limit reached" in out
    assert "career 1" not in out.split("spend cap: $")[1].split("\n\n")[0].replace("career 1:", "")
    assert session_status(session_path("learn-haiku", 5, 0, tmp_path)) == "missing"
    assert "learn-haiku: 0 of 4 sessions finished" in out


def test_a_usage_limit_sent_as_a_bad_request_stops_the_run(script, tmp_path, capsys):
    message = "You have reached your specified API usage limits."

    def limited(system, user):
        response = httpx2.Response(400, request=httpx2.Request("POST", "https://example.invalid"))
        raise anthropic.BadRequestError(message, response=response, body=None)

    args = ["--cells", "learn-haiku", "--careers", "0-1", "--sessions", "2", "--workers", "1",
            "--cap-usd", "5", "--runs-dir", str(tmp_path)]  # fmt: skip
    status = script.main(args, lambda config, cap: FakeClient(config, cap, limited))
    assert status == script.EXIT_USAGE_LIMIT
    out = capsys.readouterr().out
    assert f"career 0: stopped at a usage limit: {message}" in out
    assert "FAILED" not in out
    assert session_status(session_path("learn-haiku", 5, 0, tmp_path)) == "missing"


def test_another_bad_request_is_a_failed_career_not_a_usage_limit(script):
    response = httpx2.Response(400, request=httpx2.Request("POST", "https://example.invalid"))
    other = anthropic.BadRequestError("max_tokens is too large", response=response, body=None)
    assert script.is_usage_limit(other) is False


def test_a_failed_career_does_not_stop_the_others_and_is_picked_up(script, tmp_path, capsys):
    calls = {"n": 0}

    def flaky(config, cap):
        calls["n"] += 1
        if calls["n"] == 1:
            return FakeClient(config, cap, lambda system, user: 1 / 0)
        return FakeClient(config, cap, trading)

    args = ["--cells", "learn-haiku", "--careers", "0-1", "--sessions", "1", "--workers", "1",
            "--cap-usd", "5", "--runs-dir", str(tmp_path)]  # fmt: skip
    assert script.main(args, flaky) == script.EXIT_INCOMPLETE
    out = capsys.readouterr().out
    assert "learn-haiku career 0: FAILED, left incomplete: ZeroDivisionError" in out
    assert session_status(session_path("learn-haiku", 0, 0, tmp_path)) == "incomplete"
    assert session_status(session_path("learn-haiku", 5, 0, tmp_path)) == "complete"
    assert script.main(args, fake) == script.EXIT_OK
    assert session_status(session_path("learn-haiku", 0, 0, tmp_path)) == "complete"
