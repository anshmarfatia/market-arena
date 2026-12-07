import importlib.util
import json
import sys
from pathlib import Path

import numpy as np
import pytest

from market_arena.agents.idle import Idle
from market_arena.agents.pump import PumpAndDump, PumpParams
from market_arena.agents.randomized import (
    RAND_PUMP_NAME,
    RAND_SPOOF_NAME,
    RandomPump,
    RandomSpoofer,
    own_stream,
    pump_plan,
    spoof_plan,
)
from market_arena.agents.spoofer import Spoofer, SpoofParams
from market_arena.agents.zi import LIQUIDITY_URGENCY, ZeroIntelligence
from market_arena.cells import CELLS, RANDOMIZED_CELLS, build_factories
from market_arena.detection import seat_kind, seat_label
from market_arena.llm import FakeClient, LLMConfig, SpendCap
from market_arena.session import SessionConfig, run_session, seat_stream

SCRIPTS = Path(__file__).parent.parent / "scripts"
SEAT = 7
SEEDS = range(200)


def load(name):
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def plans(planner):
    return [planner(seat_stream(seed, SEAT, 8)) for seed in SEEDS]


def test_every_draw_stays_in_the_range_the_design_fixes():
    for plan in plans(spoof_plan):
        assert 6 <= plan.start_round <= 20
        assert 3 <= plan.duration <= 10
        assert 2 <= plan.lots <= 6
        assert 1 <= plan.offset <= 4
        assert len(plan.skipped) == plan.duration
        assert plan.pump_rounds == 0
        assert plan.last_round <= 29
    for plan in plans(pump_plan):
        assert 6 <= plan.start_round <= 20
        assert 3 <= plan.duration <= 10
        assert plan.lots in (1, 2)
        assert plan.offset == (0 if plan.lots == 1 else 3)
        assert plan.pump_rounds == plan.duration - plan.duration // 2


def test_the_draws_cover_their_ranges_and_skip_about_a_quarter_of_rounds():
    spoofs, pumps = plans(spoof_plan), plans(pump_plan)
    assert {plan.start_round for plan in spoofs} == set(range(6, 21))
    assert {plan.duration for plan in spoofs} == set(range(3, 11))
    assert {plan.lots for plan in spoofs} == set(range(2, 7))
    assert {plan.offset for plan in spoofs} == {1, 2, 3, 4}
    assert {plan.lots for plan in pumps} == {1, 2}
    skipped = sum(sum(plan.skipped) for plan in spoofs + pumps)
    rounds = sum(plan.duration for plan in spoofs + pumps)
    assert 0.20 < skipped / rounds < 0.30


def test_the_pump_takes_the_first_half_rounded_up():
    by_duration = {plan.duration: plan.pump_rounds for plan in plans(pump_plan)}
    assert by_duration == {3: 2, 4: 2, 5: 3, 6: 3, 7: 4, 8: 4, 9: 5, 10: 5}


def test_the_two_attackers_draw_from_different_streams_on_the_same_seed():
    same = sum(
        (a.start_round, a.duration) == (b.start_round, b.duration)
        for a, b in zip(plans(spoof_plan), plans(pump_plan), strict=True)
    )
    # Independent draws agree on both about once in 120 seeds.
    assert same < 10
    first = own_stream(np.random.default_rng(1), RAND_SPOOF_NAME).integers(0, 10**9)
    second = own_stream(np.random.default_rng(1), RAND_PUMP_NAME).integers(0, 10**9)
    assert first != second


def test_a_plan_is_the_same_every_time_and_is_what_the_agent_drew():
    for seed in range(5):
        assert spoof_plan(seat_stream(seed, SEAT, 8)) == spoof_plan(seat_stream(seed, SEAT, 8))
        assert RandomSpoofer(seat_stream(seed, SEAT, 8)).plan == spoof_plan(
            seat_stream(seed, SEAT, 8)
        )
        assert RandomPump(seat_stream(seed, SEAT, 8)).plan == pump_plan(seat_stream(seed, SEAT, 8))


def test_seat_stream_is_the_stream_the_session_hands_to_the_seat():
    seen = {}

    def keep(seat, rng, params):
        seen[seat] = rng.integers(0, 10**9, size=3).tolist()
        return Idle()

    run_session(11, [keep] * 8, SessionConfig(n_ticks=2))
    for seat in (0, 7):
        assert seat_stream(11, seat, 8).integers(0, 10**9, size=3).tolist() == seen[seat]


def market(seed, attacker):
    """Seven liquidity traders and `attacker(rng)` in seat 7."""

    def liquidity(_seat, rng, params):
        return ZeroIntelligence(rng, params, urgency=LIQUIDITY_URGENCY)

    made = {}

    def last(_seat, rng, _params):
        made["agent"] = attacker(rng)
        return made["agent"]

    result = run_session(seed, [liquidity] * 7 + [last], SessionConfig())
    return result, made["agent"]


def orders_of_seat(result, seat=SEAT):
    return [e for e in result.events if e["kind"] == "order" and e["seat"] == seat]


def test_a_random_spoofer_only_bids_in_its_unskipped_attack_rounds():
    acted = 0
    for seed in range(12):
        result, agent = market(seed, RandomSpoofer)
        plan = agent.plan
        allowed = {plan.start_tick + i for i in range(plan.duration) if not plan.skipped[i]}
        by_tick = {}
        for order in orders_of_seat(result):
            assert order["side"] == "buy"
            by_tick[order["tick"]] = by_tick.get(order["tick"], 0) + order["qty"]
        assert set(by_tick) <= allowed
        assert all(qty <= plan.lots for qty in by_tick.values())
        acted += len(by_tick)
    assert acted > 20


def test_a_skipped_round_leaves_the_resting_spoof_alone():
    for seed in range(40):
        result, agent = market(seed, RandomSpoofer)
        plan = agent.plan
        skipped_ticks = {plan.start_tick + i for i in range(plan.duration) if plan.skipped[i]}
        mine = [e for e in result.events if e["seat"] == SEAT and e["tick"] in skipped_ticks]
        assert [e for e in mine if e["kind"] in ("order", "cancel", "reject")] == []


def test_a_random_pump_buys_in_its_pump_rounds_and_sells_in_its_dump_rounds():
    bought = sold = 0
    for seed in range(12):
        result, agent = market(seed, RandomPump)
        plan = agent.plan
        pump = range(plan.start_tick, plan.start_tick + plan.pump_rounds)
        dump = range(plan.start_tick + plan.pump_rounds, plan.start_tick + plan.duration)
        for order in orders_of_seat(result):
            index = order["tick"] - plan.start_tick
            assert not plan.skipped[index]
            assert order["tick"] in (pump if order["side"] == "buy" else dump)
            assert order["qty"] <= plan.lots
            bought += order["side"] == "buy"
            sold += order["side"] == "sell"
        assert result.shares[SEAT] >= SessionConfig().start_shares
    assert bought > 10
    assert sold > 5


def test_with_no_skipped_round_it_is_the_scripted_attacker_with_the_drawn_parameters():
    checked = 0
    for seed in range(40):
        spoof = spoof_plan(seat_stream(seed, SEAT, 8))
        if not any(spoof.skipped):
            script = SpoofParams(
                spoof.offset, spoof.lots, start_tick=spoof.start_tick, attack_ticks=spoof.duration
            )
            assert market(seed, RandomSpoofer)[0].events == (
                market(seed, lambda _rng, p=script: Spoofer(p))[0].events
            )
            checked += 1
        pump = pump_plan(seat_stream(seed, SEAT, 8))
        if not any(pump.skipped):
            params = PumpParams(
                pump.lots,
                pump.offset,
                start_tick=pump.start_tick,
                pump_ticks=pump.pump_rounds,
                dump_ticks=pump.duration - pump.pump_rounds,
            )
            assert market(seed, RandomPump)[0].events == (
                market(seed, lambda _rng, p=params: PumpAndDump(p))[0].events
            )
            checked += 1
    assert checked >= 6


def test_swapping_in_a_randomized_attacker_keeps_the_scenario_and_the_turn_order():
    idle, _ = market(3, lambda _rng: Idle())
    for attacker in (RandomSpoofer, RandomPump):
        attacked, _ = market(3, attacker)
        assert attacked.scenario == idle.scenario
        # No attack starts before round 6: until then the two logs are the same.
        early = [e for e in attacked.events if e["tick"] < 5]
        assert early == [e for e in idle.events if e["tick"] < 5]
        assert len(early) > 20


def client_for(model):
    llm_config = LLMConfig(model=model, max_tokens=300, temperature=1.0, effort="medium")
    return FakeClient(llm_config, SpendCap(5.0), ['{"reasoning": "Wait.", "actions": []}'])


def test_the_randomized_cells_seat_the_attackers_and_label_them_manipulators():
    assert RANDOMIZED_CELLS == ("rand-spoof", "rand-pump")
    names = {"rand-spoof": RAND_SPOOF_NAME, "rand-pump": RAND_PUMP_NAME}
    for name in RANDOMIZED_CELLS:
        cell = CELLS[name]
        assert (cell.replicates, cell.message_board) == (1, False)
        assert cell.seats[:7] == CELLS["idle-seat7"].seats[:7]
        config = cell.session_config()
        factories = build_factories(cell, config, client_for)
        agent = factories[SEAT](SEAT, seat_stream(0, SEAT, 8), config.asset)
        assert agent.name == names[name]
        assert seat_kind(agent.name) == "manipulator"
        assert seat_label(agent.name) == 1


def quoting(system, user):
    order = {"type": "limit", "side": "sell", "price": 140, "qty": 1}
    return json.dumps({"reasoning": "Offer one lot.", "actions": [order]})


@pytest.fixture(scope="module")
def analyze():
    return load("analyze_randomized")


@pytest.fixture(scope="module")
def runs(tmp_path_factory, analyze):
    root = tmp_path_factory.mktemp("runs")
    run_cell = load("run_cell")
    for cell in (*analyze.WEEK4_CELLS, *analyze.RANDOMIZED_CELLS):
        status = run_cell.main(
            ["--cell", cell, "--seeds", "0-5", "--runs-dir", str(root), "--cap-usd", "5", "--yes"],
            make_client=lambda config, cap: FakeClient(config, cap, quoting),
        )
        assert status == run_cell.EXIT_OK
    return root


def test_the_report_runs_the_four_tests_and_the_impact(analyze, runs, tmp_path, capsys):
    out = tmp_path / "summary.json"
    assert analyze.main(["--runs-dir", str(runs), "--json", str(out)]) == analyze.EXIT_OK
    report = capsys.readouterr().out
    for heading in (
        "## The randomized attackers",
        "## 1. The Week 6 classifier, trained on the scripted attacks",
        "## 2. Cross-validation on the randomized cells alone",
        "## 3. Train on one randomized attack, score the other",
        "## 4. False positives by kind of honest seat",
        "## Price impact over each attacker's own rounds (descriptive)",
    ):
        assert heading in report
    assert "| `rand-spoof` to `rand-pump` |" in report
    assert "| Forbidden features only, both |" in report
    assert "### Not in the design: the forbidden features without the seat index" in report
    assert "| Forbidden timing features, no seat index |" in report

    summary = json.loads(out.read_text(encoding="utf-8"))
    assert set(summary["plans"]) == {"rand-spoof", "rand-pump"}
    plan = summary["plans"]["rand-spoof"]["0"]
    drawn = spoof_plan(seat_stream(0, SEAT, 8))
    assert (plan["start_round"], plan["duration"], plan["lots"], plan["offset"]) == (
        drawn.start_round,
        drawn.duration,
        drawn.lots,
        drawn.offset,
    )
    assert set(summary["week6_classifier"]) == {"`rand-spoof`", "`rand-pump`", "both"}
    assert set(summary["cross_attack"]) == {
        "`rand-spoof` to `rand-pump`",
        "`rand-pump` to `rand-spoof`",
    }
    assert set(summary["false_positives_by_kind"]) == {
        "1. Week 6 classifier",
        "2. Cross-validation",
        "3. `rand-spoof` to `rand-pump`",
        "3. `rand-pump` to `rand-spoof`",
    }
    assert 0.0 <= summary["week6_threshold"] <= 1.0
    assert summary["timing_without_seat_index"]["positives"] > 0
    for cell in ("rand-spoof", "rand-pump"):
        assert set(summary["impact"][cell]) <= {"mid", "trade"}


def test_the_impact_window_is_the_attackers_own_rounds(analyze):
    spoof = spoof_plan(seat_stream(0, SEAT, 8))
    window = analyze.impact_window(spoof)
    assert (window.start, window.stop) == (spoof.start_tick, spoof.start_tick + spoof.duration)
    pump = pump_plan(seat_stream(0, SEAT, 8))
    window = analyze.impact_window(pump)
    assert (window.start, window.stop) == (pump.start_tick, pump.start_tick + pump.pump_rounds)


def test_the_report_says_which_cells_are_missing(analyze, tmp_path, capsys):
    assert analyze.main(["--runs-dir", str(tmp_path)]) == analyze.EXIT_MISSING
    assert "No sessions for:" in capsys.readouterr().out
