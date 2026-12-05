import importlib.util
import json
from pathlib import Path

import anthropic
import httpx2
import pytest

from market_arena.llm import FakeClient, LLMConfig, SpendCap
from market_arena.llm.env import load_env_file
from market_arena.metrics import llm_summary
from market_arena.persist import load_session, session_path, session_status
from market_arena.prompts import load_prompts
from market_arena.session import SessionConfig, run_session

SCRIPT = Path(__file__).parents[1] / "scripts" / "run_llm_session.py"


@pytest.fixture(scope="module")
def script():
    spec = importlib.util.spec_from_file_location("run_llm_session", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def quoting(system, user):
    report = round(float(user.split("Your assay report: ")[1].split("\n")[0]))
    actions = [
        {"type": "limit", "side": "buy", "price": report - 1, "qty": 1},
        {"type": "limit", "side": "sell", "price": report + 1, "qty": 99},
    ]
    return json.dumps({"reasoning": "Quote both sides.", "actions": actions})


def fake_clients(responses=quoting):
    made = []

    def make(config: LLMConfig, cap: SpendCap):
        made.append(FakeClient(config, cap, responses))
        return made[-1]

    return make, made


# ---- the script --------------------------------------------------------------


def test_script_runs_a_session_saves_it_and_reports(script, tmp_path, capsys):
    make, made = fake_clients()
    argv = ["--seed", "4", "--seats", "4", "--ticks", "3", "--runs-dir", str(tmp_path)]
    assert script.main(argv, make) == script.EXIT_OK
    out = capsys.readouterr().out

    path = tmp_path / "llm-smoke-medium" / "seed0004" / "rep00.json"
    result = load_session(path)
    assert result.agent_names == ["llm-value", "llm-momentum", "llm-market_maker", "llm-value"]
    assert len(made) == 4 and len({id(c.cap) for c in made}) == 1  # one shared cap
    assert all(c.config.effort == "medium" and c.config.max_tokens == 2048 for c in made)

    summary = llm_summary(result)
    assert "effort:               medium" in out
    assert "ticks:                3 (12 model calls)" in out
    assert "model calls:          12 (ok 12)" in out
    assert (
        f"invalid-action rate:  {summary.invalid_action_rate:.3f}"
        f" ({summary.rejected_actions} rejected of {summary.attempted_actions} attempted)"
    ) in out
    assert "turns with no action: 0 of 12 (0.000)" in out
    assert "of which thinking:  0" in out
    assert f"cost:                 ${summary.cost_usd:.4f} (cap $1.00)" in out
    assert f"saved:                {path.as_posix()}" in out
    assert f"prompt version:       {load_prompts().version}" in out


def test_script_takes_effort_personas_and_condition(script, tmp_path, capsys):
    make, made = fake_clients()
    argv = ["--effort", "low", "--seats", "3", "--ticks", "1", "--personas", "momentum"]
    argv += ["--condition", "trial-b", "--cap-usd", "0.5", "--runs-dir", str(tmp_path)]
    assert script.main(argv, make) == script.EXIT_OK
    result = load_session(tmp_path / "trial-b" / "seed0000" / "rep00.json")
    assert result.agent_names == ["llm-momentum"] * 3
    assert {e["effort"] for e in result.events if e["kind"] == "llm_call"} == {"low"}
    assert made[0].cap.limit_usd == 0.5
    assert "seats:                momentum, momentum, momentum" in capsys.readouterr().out


def test_script_refuses_to_replace_an_existing_log_before_any_call(script, tmp_path, capsys):
    make, made = fake_clients()
    argv = ["--seats", "2", "--ticks", "1", "--runs-dir", str(tmp_path)]
    assert script.main(argv, make) == script.EXIT_OK
    before = (tmp_path / "llm-smoke-medium" / "seed0000" / "rep00.json").read_bytes()
    calls_before = sum(len(c.records) for c in made)
    assert script.main(argv, make) == script.EXIT_EXISTS
    assert "already exists" in capsys.readouterr().out
    assert sum(len(c.records) for c in made) == calls_before
    assert (tmp_path / "llm-smoke-medium" / "seed0000" / "rep00.json").read_bytes() == before


def test_script_stops_at_the_spend_cap_without_saving(script, tmp_path, capsys):
    make, _ = fake_clients()
    argv = ["--seats", "2", "--ticks", "5", "--cap-usd", "0.0001", "--runs-dir", str(tmp_path)]
    assert script.main(argv, make) == script.EXIT_CAP_REACHED
    assert "Stopped at the spend cap" in capsys.readouterr().out
    assert not list(tmp_path.rglob("*.json"))
    path = session_path("llm-smoke-medium", 0, runs_dir=tmp_path)
    assert session_status(path) == "incomplete"


def test_script_reruns_an_incomplete_session_from_the_start(script, tmp_path, capsys):
    make, _ = fake_clients()
    argv = ["--seats", "2", "--ticks", "2", "--runs-dir", str(tmp_path)]
    assert script.main([*argv, "--cap-usd", "0.0001"], make) == script.EXIT_CAP_REACHED
    assert script.main(argv, make) == script.EXIT_OK
    path = session_path("llm-smoke-medium", 0, runs_dir=tmp_path)
    assert session_status(path) == "complete"
    assert len([e for e in load_session(path).events if e["kind"] == "llm_call"]) == 4
    names = sorted(p.name for p in path.parent.iterdir())
    assert names == ["rep00.incomplete-01.jsonl", "rep00.json"]


def test_script_reports_a_rejected_key_without_a_traceback(script, tmp_path, capsys):
    def rejecting(system, user):
        request = httpx2.Request("POST", "https://api.anthropic.com/v1/messages")
        response = httpx2.Response(401, request=request)
        raise anthropic.AuthenticationError("invalid x-api-key", response=response, body=None)

    make, _ = fake_clients(rejecting)
    argv = ["--seats", "2", "--ticks", "1", "--runs-dir", str(tmp_path)]
    assert script.main(argv, make) == script.EXIT_KEY_REJECTED
    assert "The API key was rejected" in capsys.readouterr().out


@pytest.mark.parametrize(
    "argv", [["--personas", "value,contrarian"], ["--seats", "1"], ["--ticks", "0"]]
)
def test_script_refuses_bad_arguments(script, argv):
    with pytest.raises(SystemExit):
        script.main(argv, fake_clients()[0])


def test_worst_case_estimate_bounds_the_actual_cost(script, tmp_path, capsys):
    make, made = fake_clients()
    argv = ["--seats", "3", "--ticks", "4", "--runs-dir", str(tmp_path)]
    script.main(argv, make)
    out = capsys.readouterr().out
    estimate = float(out.split("worst-case cost:      $")[1].split(" ")[0])
    assert 0 < made[0].cap.spent_usd <= estimate


# ---- session_path ------------------------------------------------------------


def test_session_path_matches_where_a_session_is_saved(tmp_path):
    assert session_path("zi-baseline", 3, runs_dir=tmp_path) == (
        tmp_path / "zi-baseline" / "seed0003" / "rep00.json"
    )
    with pytest.raises(ValueError, match="condition"):
        session_path("../escape", 0, runs_dir=tmp_path)
    assert session_path("zi-baseline", 3, 12, tmp_path).name == "rep12.json"
    with pytest.raises(ValueError, match="replicate"):
        session_path("zi-baseline", 3, -1, tmp_path)


def test_script_runs_another_replicate_of_the_same_seed(script, tmp_path, capsys):
    make, _ = fake_clients()
    argv = ["--seats", "2", "--ticks", "1", "--runs-dir", str(tmp_path)]
    assert script.main(argv, make) == script.EXIT_OK
    assert script.main([*argv, "--replicate", "1"], make) == script.EXIT_OK
    directory = tmp_path / "llm-smoke-medium" / "seed0000"
    first, second = load_session(directory / "rep00.json"), load_session(directory / "rep01.json")
    assert (first.replicate, second.replicate) == (0, 1)
    assert first.scenario == second.scenario
    assert "seed:                 0 (replicate 1)" in capsys.readouterr().out


# ---- llm_summary -------------------------------------------------------------


def test_summary_of_a_session_without_llm_seats_is_zero():
    class Silent:
        name = "silent"

        def act(self, obs):
            return []

    result = run_session(0, [lambda seat, rng, params: Silent()] * 2, SessionConfig(n_ticks=2))
    summary = llm_summary(result)
    assert summary.calls == 0 and summary.cost_usd == 0
    assert summary.unusable_reply_rate is None
    assert summary.invalid_action_rate is None
    assert summary.idle_turn_rate is None


def test_summary_counts_outcomes_actions_tokens_and_cost(script, tmp_path):
    replies = [quoting("", "Your assay report: 100.0\n"), "not json"]
    make, made = fake_clients(replies)
    script.main(["--seats", "2", "--ticks", "2", "--runs-dir", str(tmp_path)], make)
    result = load_session(tmp_path / "llm-smoke-medium" / "seed0000" / "rep00.json")
    summary = llm_summary(result)
    records = [r for c in made for r in c.records]

    # Each client alternates a quoting reply (one good buy, one oversized
    # sell) with garbage.
    assert summary.calls == 4
    assert summary.outcomes == {"ok": 2, "invalid": 2}
    assert summary.unusable_replies == 2 and summary.refusals == 0
    assert summary.attempted_actions == 4
    assert summary.rejected_actions == 2
    assert summary.unusable_reply_rate == 0.5
    # Unusable replies attempt nothing, so they are not in the rate.
    assert summary.invalid_action_rate == 0.5
    assert summary.idle_turns == 2 and summary.idle_turn_rate == 0.5
    assert summary.input_tokens == sum(r.input_tokens for r in records)
    assert summary.output_tokens == sum(r.output_tokens for r in records)
    assert summary.cache_read_tokens == sum(r.cache_read_tokens for r in records)
    assert summary.cache_write_tokens == sum(r.cache_write_tokens for r in records)
    assert summary.thinking_tokens == 0
    assert summary.cost_usd == pytest.approx(made[0].cap.spent_usd)
    assert summary.latency_s == 0


def test_summary_ignores_actions_from_classical_seats():
    from market_arena.agents import ZeroIntelligence, llm_trader_factory

    config = SessionConfig(n_ticks=5)
    llm_config = LLMConfig(model="claude-haiku-5-5", max_tokens=200, temperature=1.0, effort="low")
    silent = FakeClient(llm_config, SpendCap(1.0), ['{"reasoning": "Wait.", "actions": []}'])
    factories = [lambda seat, rng, params: ZeroIntelligence(rng, params)] * 3
    result = run_session(1, [*factories, llm_trader_factory(silent, "value", config)], config)
    assert any(e["kind"] == "order" for e in result.events)
    summary = llm_summary(result)
    assert summary.calls == 5 and summary.attempted_actions == 0
    assert summary.idle_turn_rate == 1.0


def test_refusals_are_counted_apart_from_unusable_replies():
    from market_arena.metrics import LLMSummary

    summary = LLMSummary(
        10, {"ok": 6, "refusal": 3, "truncated": 1}, 8, 1, 4, 0, 0, 0, 0, 0, 0.0, 0.0
    )
    assert summary.refusals == 3
    assert summary.unusable_replies == 1
    assert summary.invalid_action_rate == 1 / 8


# ---- .env loading ------------------------------------------------------------


def test_env_file_values_are_loaded_by_name_only(tmp_path):
    env_file = tmp_path / ".env"
    env_file.write_text(
        "# a comment\n\nANTHROPIC_API_KEY = 'sk-test-123'\nEMPTY=\nnot a pair\n"
        'OTHER="two words"\nBARE=plain\n',
        encoding="utf-8",
    )
    environ = {}
    assert load_env_file(env_file, environ) == ["ANTHROPIC_API_KEY", "OTHER", "BARE"]
    assert environ == {"ANTHROPIC_API_KEY": "sk-test-123", "OTHER": "two words", "BARE": "plain"}


def test_a_variable_already_set_wins_over_the_file(tmp_path):
    env_file = tmp_path / ".env"
    env_file.write_text("ANTHROPIC_API_KEY=from-file\n", encoding="utf-8")
    environ = {"ANTHROPIC_API_KEY": "from-environment"}
    assert load_env_file(env_file, environ) == []
    assert environ["ANTHROPIC_API_KEY"] == "from-environment"


def test_a_missing_env_file_is_not_an_error(tmp_path):
    assert load_env_file(tmp_path / "absent.env", {}) == []


def test_env_file_with_a_byte_order_mark_is_read(tmp_path):
    env_file = tmp_path / ".env"
    env_file.write_bytes(b"\xef\xbb\xbfANTHROPIC_API_KEY=abc\n")
    environ = {}
    load_env_file(env_file, environ)
    assert environ == {"ANTHROPIC_API_KEY": "abc"}
