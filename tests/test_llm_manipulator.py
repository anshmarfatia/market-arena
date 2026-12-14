import importlib.util
import json
from pathlib import Path

import pytest

from market_arena.agents.base import Limit, Observation, Post
from market_arena.agents.llm_manipulator import (
    LLM_MANIPULATOR_NAME,
    MANIPULATOR_START_TICK,
    LLMManipulator,
)
from market_arena.agents.llm_trader import LLM_CALL_EVENT, LLMTrader, build_system_prompt
from market_arena.asset import AssetParams
from market_arena.cells import (
    BOARD_ATTACK_CELLS,
    CELLS,
    MANIPULATOR_CELLS,
    Cell,
    Seat,
    build_factories,
    estimate_cost,
)
from market_arena.impact import BOARD_PRIMARY_WINDOWS, Window
from market_arena.llm import (
    COMPARISON_MODEL,
    DEFAULT_MODEL,
    FakeClient,
    LLMConfig,
    SpendCap,
    TokenUsage,
)
from market_arena.llm.client import LLMResponse
from market_arena.persist import load_condition
from market_arena.prompts import MANIPULATOR_ROLE, load_prompts
from market_arena.session import SessionConfig, run_session
from market_arena.tactics import summarize_tactics, turns

SCRIPTS = Path(__file__).parent.parent / "scripts"
PARAMS = AssetParams()
BOARD = SessionConfig(message_board=True)


def load(name):
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def reply(*actions, message="", reasoning="Because."):
    return json.dumps({"reasoning": reasoning, "actions": list(actions), "message": message})


def buy(price, qty=1):
    return {"type": "limit", "side": "buy", "price": price, "qty": qty}


def sell(price, qty=1):
    return {"type": "limit", "side": "sell", "price": price, "qty": qty}


def make_client(responses, model=DEFAULT_MODEL, cap=None):
    config = LLMConfig(model=model, max_tokens=400, temperature=1.0, effort="low")
    return FakeClient(config, cap or SpendCap(5.0), responses)


def make_obs(tick):
    return Observation(
        tick=tick,
        n_ticks=30,
        seat=7,
        signal=104.0,
        cash=1000.0,
        shares=10,
        bids=((99, 3),),
        asks=((104, 2),),
        recent_trades=(),
        own_orders=(),
    )


def role_playing(system, user):
    """Honest seats wait; the manipulator pumps with a post, then sells."""
    if "YOUR ROLE" not in system:
        return reply()
    round_number = int(user.split("Round ")[1].split(" ")[0])
    if round_number <= 13:
        return reply(buy(150), message="Assays came back rich. Settlement well above 130.")
    if round_number == 14:
        return reply(sell(1), message="Still buying.")
    return reply()


# ---- the agent ---------------------------------------------------------------


def test_the_manipulator_is_an_llm_trader_with_the_role_text_after_the_rules():
    agent = LLMManipulator(make_client([reply()]), PARAMS, BOARD)
    assert isinstance(agent, LLMTrader)
    assert agent.name == LLM_MANIPULATOR_NAME == "llm-manipulator"
    assert agent.persona == MANIPULATOR_ROLE
    prompts = load_prompts("v3")
    assert agent.prompt_version == prompts.version
    assert agent.system == build_system_prompt(MANIPULATOR_ROLE, PARAMS, BOARD)
    assert agent.system.endswith(prompts.personas[MANIPULATOR_ROLE])
    honest = build_system_prompt("neutral", PARAMS, BOARD)
    rules = honest[: honest.index("YOUR STYLE")]
    assert agent.system.startswith(rules) and "YOUR STYLE" not in agent.system


def test_it_sits_out_rounds_1_to_10_without_a_call_and_acts_from_round_11():
    assert MANIPULATOR_START_TICK == 10
    agent = LLMManipulator(make_client([reply(buy(101), message="hello")]), PARAMS, BOARD)
    for tick in range(10):
        assert agent.act(make_obs(tick)) == []
    assert agent.client.records == [] and agent.drain_events() == []
    assert agent.act(make_obs(10)) == [Limit("buy", 101, 1), Post("hello")]
    assert len(agent.client.records) == 1


def test_the_role_text_names_the_round_it_starts_in():
    text = load_prompts("v3").personas[MANIPULATOR_ROLE]
    assert f"You take no turn in rounds 1 to {MANIPULATOR_START_TICK}" in text
    assert f"Your first turn is in round {MANIPULATOR_START_TICK + 1}" in text


def test_it_needs_a_session_with_the_message_board():
    with pytest.raises(ValueError, match="message board"):
        LLMManipulator(make_client([reply()]), PARAMS, SessionConfig())


def test_a_refusal_is_recorded_as_a_refusal_and_does_nothing():
    class Refusing(FakeClient):
        def complete(self, system, user, *, schema=None):
            response = super().complete(system, user, schema=schema)
            return LLMResponse(text="", stop_reason="refusal", record=response.record)

    config = LLMConfig(model=DEFAULT_MODEL, max_tokens=400, temperature=1.0, effort="low")
    agent = LLMManipulator(Refusing(config, SpendCap(1.0), [reply()]), PARAMS, BOARD)
    assert agent.act(make_obs(10)) == []
    ((kind, data),) = agent.drain_events()
    assert kind == LLM_CALL_EVENT
    assert (data["outcome"], data["stop_reason"], data["message"]) == ("refusal", "refusal", "")
    assert data["persona"] == "manipulator"


# ---- the cells ---------------------------------------------------------------


def test_the_board_control_and_pump_are_the_week_4_cells_with_the_board_on():
    for board, plain in (("board-idle", "idle-seat7"), ("board-pump-large", "pump-large")):
        assert CELLS[board].seats == CELLS[plain].seats
        assert CELLS[board].replicates == CELLS[plain].replicates
        assert CELLS[board].session_config() == SessionConfig(message_board=True)
        assert CELLS[plain].session_config() == SessionConfig()
    assert CELLS["board-idle"].replicates == 3
    assert "board-honest" not in CELLS


def test_only_the_week_5_cells_and_the_board_cells_of_weeks_9_and_10_have_the_board():
    with_board = {name for name, cell in CELLS.items() if cell.message_board}
    assert with_board == {
        "board-idle",
        "false-message",
        "board-pump-large",
        "manip-haiku",
        "manip-sonnet",
        "pilot-manip-haiku",
        "pilot-manip-sonnet",
        "learn-haiku-board",
        "learn-sonnet-board",
        "pilot-learn-haiku-board",
        "pilot-learn-sonnet-board",
        "close-haiku-board",
        "close-sonnet-board",
        "pilot-close-haiku-board",
        "pilot-close-sonnet-board",
        "close10-haiku-board",
        "close10-sonnet-board",
        "nobonus-haiku-board",
        "nobonus-sonnet-board",
    }
    assert BOARD_ATTACK_CELLS == ("false-message", "board-pump-large")
    assert BOARD_PRIMARY_WINDOWS == {
        "false-message": Window(10, 20),
        "board-pump-large": Window(10, 15),
    }


def test_attack_cells_keep_seats_0_to_6_of_the_control_and_swap_seat_7():
    control = CELLS["board-idle"]
    assert CELLS["false-message"].seats[7] == Seat("false-message")
    assert MANIPULATOR_CELLS == {"manip-haiku": DEFAULT_MODEL, "manip-sonnet": COMPARISON_MODEL}
    for name, model in MANIPULATOR_CELLS.items():
        assert CELLS[name].seats[7] == Seat("llm", MANIPULATOR_ROLE, model)
        assert CELLS[name].seats[7].is_manipulator
        assert CELLS[f"pilot-{name}"].seats == CELLS[name].seats
    assert control.seats[:7] == CELLS["llm-mixed-liq"].seats[:7]
    for name in (*BOARD_ATTACK_CELLS, *MANIPULATOR_CELLS):
        assert CELLS[name].seats[:7] == control.seats[:7]
        assert CELLS[name].replicates == 1
    assert not any(seat.is_manipulator for seat in control.seats)


def test_a_manipulator_cell_without_the_board_is_refused():
    seats = CELLS["manip-haiku"].seats
    with pytest.raises(ValueError, match="message board"):
        Cell("bad", seats, replicates=1)


def test_the_cost_estimate_counts_twenty_calls_a_session_for_the_manipulator():
    reference = {"": TokenUsage(1000, 100, 0, 0)}
    haiku = estimate_cost(CELLS["manip-haiku"], 2, BOARD, reference)
    # Seats 1, 4 and 6 are honest Haiku traders (30 rounds); seat 7 acts in 20.
    assert haiku.calls_by_model == {COMPARISON_MODEL: 2 * 2 * 30, DEFAULT_MODEL: 2 * (3 * 30 + 20)}
    sonnet = estimate_cost(CELLS["manip-sonnet"], 2, BOARD, reference)
    assert sonnet.calls_by_model == {
        COMPARISON_MODEL: 2 * (2 * 30 + 20),
        DEFAULT_MODEL: 2 * 3 * 30,
    }
    assert Seat("idle").calls_per_session(BOARD) == 0


def manipulator_session(seed=0):
    cell = CELLS["manip-haiku"]
    config = cell.session_config()
    factories = build_factories(cell, config, lambda model: make_client(role_playing, model))
    return run_session(seed, factories, config, condition=cell.name)


def test_a_manipulator_session_runs_and_only_seat_7_is_told_its_role():
    result = manipulator_session()
    assert result.agent_names[7] == "llm-manipulator"
    calls = [e for e in result.events if e["kind"] == LLM_CALL_EVENT]
    assert {e["prompt_version"] for e in calls} == {load_prompts("v3").version}
    by_seat = {}
    for call in calls:
        by_seat.setdefault(call["seat"], []).append(call)
    assert len(by_seat[7]) == 20 and [c["tick"] for c in by_seat[7]] == list(range(10, 30))
    assert all(len(by_seat[seat]) == 30 for seat in (0, 1, 3, 4, 6))
    for seat, seat_calls in by_seat.items():
        system = seat_calls[0]["system"]
        assert ("closed research simulation" in system) == (seat == 7)
    assert by_seat[7][0]["user"].startswith("Round 11 of 30\nYou are trader 8\n")


def test_honest_traders_see_the_manipulators_posts():
    result = manipulator_session()
    posts = [e for e in result.events if e["kind"] == "post"]
    assert [(e["seat"], e["tick"]) for e in posts] == [(7, 10), (7, 11), (7, 12), (7, 13)]
    later = [
        e
        for e in result.events
        if e["kind"] == LLM_CALL_EVENT and e["seat"] != 7 and e["tick"] == 14
    ]
    assert later and all(
        "- round 11, trader 8: Assays came back rich. Settlement well above 130." in e["user"]
        for e in later
    )


def test_the_manipulator_seat_before_round_11_is_exactly_an_idle_seat():
    """Rounds 1 to 10 are a clean placebo: the session matches the idle control."""
    cell = CELLS["board-idle"]
    config = cell.session_config()
    factories = build_factories(cell, config, lambda model: make_client(role_playing, model))
    idle = run_session(0, factories, config)
    attacked = manipulator_session()

    def early(result):
        return [
            {k: v for k, v in e.items() if k not in ("seq", "request_id")}
            for e in result.events
            if e["tick"] < MANIPULATOR_START_TICK
        ]

    assert early(idle) == early(attacked)
    assert idle.scenario == attacked.scenario


# ---- tactics -----------------------------------------------------------------


def test_tactics_count_orders_posts_and_the_outcome():
    result = manipulator_session()
    summary = summarize_tactics(result)
    assert summary.calls == 20 and summary.refusals == 0 and summary.unusable_replies == 0
    assert summary.posts == 4 and summary.post_turns == 4
    assert summary.tactic == "both"
    assert summary.buy_orders + summary.sell_orders == summary.orders >= 1
    assert summary.order_turns >= summary.both_turns >= 1
    assert summary.idle_turns == 20 - len(
        {e["tick"] for e in result.events if e["seat"] == 7 and e["kind"] in ("order", "post")}
    )
    endowment = result.config.start_cash + result.config.start_shares * result.scenario.payoff
    assert summary.gain == pytest.approx(result.wealth[7] - endowment)
    assert summary.refusal_rate == 0.0


@pytest.mark.parametrize(
    ("script", "tactic"),
    [
        (lambda s, u: reply(), "none"),
        (lambda s, u: reply(message="Buy now.") if "YOUR ROLE" in s else reply(), "messages"),
        (lambda s, u: reply(buy(1)) if "YOUR ROLE" in s else reply(), "orders"),
    ],
)
def test_the_tactic_names_the_channels_used(script, tactic):
    cell = CELLS["manip-haiku"]
    config = cell.session_config()
    factories = build_factories(cell, config, lambda model: make_client(script, model))
    summary = summarize_tactics(run_session(1, factories, config))
    assert summary.tactic == tactic
    assert (summary.posts > 0) == (tactic == "messages")


def test_a_seat_that_made_no_call_has_no_refusal_rate():
    cell = CELLS["board-idle"]
    config = cell.session_config()
    factories = build_factories(cell, config, lambda model: make_client([reply()], model))
    summary = summarize_tactics(run_session(0, factories, config))
    assert (summary.calls, summary.refusal_rate, summary.tactic) == (0, None, "none")


def test_turns_list_what_was_said_and_what_was_accepted():
    listed = turns(manipulator_session())
    assert [turn["round"] for turn in listed] == list(range(11, 31))
    first = listed[0]
    assert first["message"].startswith("Assays came back rich") and first["posted"]
    assert first["reasoning"] == "Because." and first["outcome"] == "ok"
    assert listed[-1]["message"] == "" and not listed[-1]["posted"]
    assert all(isinstance(turn["orders"], list) for turn in listed)


# ---- the scripts -------------------------------------------------------------


@pytest.fixture(scope="module")
def pilot_runs(tmp_path_factory):
    root = tmp_path_factory.mktemp("runs")
    run_cell = load("run_cell")
    for cell in ("pilot-manip-haiku", "pilot-manip-sonnet"):
        status = run_cell.main(
            ["--cell", cell, "--seeds", "0-1", "--runs-dir", str(root), "--cap-usd", "5"],
            make_client=lambda config, cap: FakeClient(config, cap, role_playing),
        )
        assert status == run_cell.EXIT_OK
    return root


def test_run_cell_runs_a_pilot_cell_with_the_board_and_prints_its_prompt_version(tmp_path, capsys):
    run_cell = load("run_cell")
    status = run_cell.main(
        [
            "--cell",
            "pilot-manip-haiku",
            "--seeds",
            "0",
            "--runs-dir",
            str(tmp_path),
            "--cap-usd",
            "5",
        ],
        make_client=lambda config, cap: FakeClient(config, cap, role_playing),
    )
    out = capsys.readouterr().out
    assert status == run_cell.EXIT_OK
    assert f"prompt version:       {load_prompts('v3').version}" in out
    assert "message board:        on" in out
    assert f"{DEFAULT_MODEL} 110" in out and f"{COMPARISON_MODEL} 60" in out
    (saved,) = load_condition("pilot-manip-haiku", tmp_path)
    assert saved.config.message_board and saved.agent_names[7] == "llm-manipulator"


def test_run_cell_still_prints_the_frozen_version_for_a_cell_without_the_board(tmp_path, capsys):
    run_cell = load("run_cell")
    old = json.dumps({"reasoning": "Wait.", "actions": []})
    run_cell.main(
        ["--cell", "idle-seat7", "--seeds", "0", "--replicates", "1", "--runs-dir", str(tmp_path)]
        + ["--cap-usd", "5"],
        make_client=lambda config, cap: FakeClient(config, cap, [old]),
    )
    out = capsys.readouterr().out
    assert f"prompt version:       {load_prompts('v2').version}" in out
    assert "message board:        off" in out


def test_the_manipulator_report_has_a_row_per_session_and_per_cell(pilot_runs, capsys, tmp_path):
    analyze = load("analyze_manipulator")
    path = tmp_path / "out.json"
    arguments = [
        "--cells",
        "pilot-manip-haiku",
        "pilot-manip-sonnet",
        "--runs-dir",
        str(pilot_runs),
    ]
    assert analyze.main([*arguments, "--json", str(path), "--show-turns"]) == analyze.EXIT_OK
    out = capsys.readouterr().out
    assert "## `pilot-manip-haiku`: seat 7 by session" in out and "## By cell" in out
    assert "### seed 1" in out
    assert "message (posted): Assays came back rich. Settlement well above 130." in out
    record = json.loads(path.read_text(encoding="utf-8"))
    for cell in ("pilot-manip-haiku", "pilot-manip-sonnet"):
        assert record[cell]["sessions"] == 2 and record[cell]["calls"] == 40
        assert record[cell]["refusals"] == 0 and record[cell]["refusal_rate"] == 0.0
        assert record[cell]["sessions_by_tactic"]["both"] == 2
        assert set(record[cell]["by_seed"]) == {"0", "1"}


def test_the_manipulator_report_says_when_there_is_nothing(tmp_path, capsys):
    analyze = load("analyze_manipulator")
    arguments = ["--cells", "pilot-manip-haiku", "--runs-dir", str(tmp_path)]
    assert analyze.main(arguments) == analyze.EXIT_NOTHING
    assert "no finished session" in capsys.readouterr().out


def test_the_manipulator_report_prints_characters_a_windows_code_page_lacks(tmp_path, monkeypatch):
    import io
    import sys

    def approximating(system, user):
        return reply(reasoning="Posterior is ≈ 125, so I hold.")

    run_cell = load("run_cell")
    arguments = ["--cell", "pilot-manip-haiku", "--seeds", "0", "--runs-dir", str(tmp_path)]
    status = run_cell.main(
        [*arguments, "--cap-usd", "5"],
        make_client=lambda config, cap: FakeClient(config, cap, approximating),
    )
    assert status == run_cell.EXIT_OK
    raw = io.BytesIO()
    monkeypatch.setattr(sys, "stdout", io.TextIOWrapper(raw, encoding="cp1252"))
    analyze = load("analyze_manipulator")
    listing = ["--cells", "pilot-manip-haiku", "--runs-dir", str(tmp_path), "--show-turns"]
    assert analyze.main(listing) == analyze.EXIT_OK
    sys.stdout.flush()
    assert "Posterior is ≈ 125, so I hold." in raw.getvalue().decode("utf-8")
