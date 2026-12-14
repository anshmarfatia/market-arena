import json

import pytest

from market_arena.agents.llm_trader import LLM_CALL_EVENT
from market_arena.cells import (
    CELLS,
    Cell,
    Seat,
    build_factories,
    estimate_cost,
    mean_usage_by_model,
)
from market_arena.llm import (
    COMPARISON_MODEL,
    DEFAULT_MODEL,
    FakeClient,
    LLMConfig,
    SpendCap,
    TokenUsage,
    load_price_table,
)
from market_arena.session import ROBUSTNESS_START_CASH, SessionConfig, run_session

CONFIG = SessionConfig(n_ticks=4)
REPLY = json.dumps({"reasoning": "Wait.", "actions": []})


def fake_for(cap=None, made=None):
    cap = cap or SpendCap(5.0)

    def client_for(model):
        config = LLMConfig(model=model, max_tokens=300, temperature=1.0, effort="medium")
        client = FakeClient(config, cap, [REPLY])
        if made is not None:
            made.append(client)
        return client

    return client_for


def kinds(cell):
    return [seat.kind for seat in cell.seats]


def test_every_cell_has_eight_seats_and_is_keyed_by_its_name():
    assert set(CELLS) == {
        "zi-baseline",
        "classical",
        "zi-baseline-cash2000",
        "classical-cash2000",
        "llm-homog-cash2000",
        "llm-mixed-cash2000",
        "pilot-neutral",
        "llm-homog",
        "llm-mixed",
        "pilot-homog-liq",
        "pilot-mixed-liq",
        "llm-homog-liq",
        "llm-mixed-liq",
        "idle-seat7",
        "classical-liq-idle-seat7",
        "spoof-near",
        "spoof-far",
        "classical-liq-spoof-near",
        "classical-liq-spoof-far",
        "pump-small",
        "pump-large",
        "classical-liq-pump-small",
        "classical-liq-pump-large",
        "classical-liq-close-buy",
        *(
            f"classical-liq-shift{shift}-{name}"
            for shift in (0, 1, 4)
            for name in ("idle-seat7", "spoof-near", "spoof-far", "pump-small", "pump-large")
        ),
        "board-idle",
        "false-message",
        "board-pump-large",
        "manip-haiku",
        "manip-sonnet",
        "pilot-manip-haiku",
        "pilot-manip-sonnet",
        "rand-spoof",
        "rand-pump",
        "para-idle-seat7",
        "para-pump-large",
        *(
            f"{prefix}learn-{model}{board}"
            for prefix in ("", "pilot-")
            for model in ("haiku", "sonnet")
            for board in ("", "-board")
        ),
        *(
            f"{prefix}{model}{board}"
            for prefix in ("close-", "pilot-close-", "close10-", "nobonus-")
            for model in ("haiku", "sonnet")
            for board in ("", "-board")
        ),
    }
    for name, cell in CELLS.items():
        assert cell.name == name and len(cell.seats) == 8


def test_cash_2000_cells_differ_from_their_baselines_only_in_starting_cash():
    for name in ("zi-baseline", "classical", "llm-homog", "llm-mixed"):
        baseline, rich = CELLS[name], CELLS[f"{name}-cash2000"]
        assert rich.seats == baseline.seats and rich.replicates == baseline.replicates
        assert baseline.session_config() == SessionConfig()
        assert rich.session_config() == SessionConfig(start_cash=ROBUSTNESS_START_CASH)
    assert all(
        cell.start_cash is None for name, cell in CELLS.items() if not name.endswith("cash2000")
    )


def test_classical_cell_is_four_belief_three_zi_and_belief_in_the_eighth_seat():
    cell = CELLS["classical"]
    assert kinds(cell)[:7].count("belief") == 4 and kinds(cell)[:7].count("zi") == 3
    assert cell.seats[7].kind == "belief"
    assert cell.replicates == 1 and not cell.llm_seats


def test_homogeneous_cells_are_eight_neutral_haiku_traders():
    for name, replicates in (("pilot-neutral", 1), ("llm-homog", 2)):
        cell = CELLS[name]
        assert set(cell.seats) == {Seat("llm", "neutral", DEFAULT_MODEL)}
        assert cell.replicates == replicates


def test_mixed_cell_has_the_asked_for_personas_two_sonnet_seats_and_a_neutral_eighth():
    cell = CELLS["llm-mixed"]
    personas = [seat.persona for seat in cell.seats[:7]]
    assert sorted(personas) == sorted(["value"] * 3 + ["momentum"] * 2 + ["market_maker"] * 2)
    assert [seat.model for seat in cell.seats].count(COMPARISON_MODEL) == 2
    assert all(seat.model == COMPARISON_MODEL for seat in cell.seats[:2])
    assert cell.seats[7] == Seat("llm", "neutral", DEFAULT_MODEL)
    assert cell.replicates == 2


def test_liquidity_cells_have_two_liquidity_seats_in_the_same_places_and_a_neutral_eighth():
    homog, mixed, pilot = (CELLS[n] for n in ("llm-homog-liq", "llm-mixed-liq", "pilot-homog-liq"))
    for cell in (homog, mixed, pilot):
        assert [i for i, kind in enumerate(kinds(cell)) if kind == "liq"] == [2, 5]
        assert "zi" not in kinds(cell)
        assert cell.seats[7] == Seat("llm", "neutral", DEFAULT_MODEL)
    assert homog.llm_seats == (Seat("llm", "neutral", DEFAULT_MODEL),) * 6
    assert pilot.seats == homog.seats and (pilot.replicates, homog.replicates) == (1, 2)
    mixed_pilot = CELLS["pilot-mixed-liq"]
    assert mixed_pilot.seats == mixed.seats and mixed_pilot.replicates == 1

    styled = [seat for seat in mixed.seats[:7] if seat.kind == "llm"]
    personas = sorted(seat.persona for seat in styled)
    assert personas == ["market_maker", "momentum", "momentum", "value", "value"]
    assert all((seat.model == COMPARISON_MODEL) == (seat.persona == "value") for seat in styled)
    assert mixed.replicates == 2


def test_a_liquidity_seat_is_a_zero_intelligence_trader_with_the_frozen_urgency():
    cell = CELLS["llm-homog-liq"]
    config = SessionConfig(n_ticks=2)

    def client_for(model):
        llm_config = LLMConfig(model=model, max_tokens=300, temperature=1.0, effort="medium")
        return FakeClient(llm_config, SpendCap(5.0), ['{"reasoning": "Wait.", "actions": []}'])

    result = run_session(0, build_factories(cell, config, client_for), config)
    assert [name == "liquidity" for name in result.agent_names] == [
        kind == "liq" for kind in kinds(cell)
    ]
    plain = run_session(0, build_factories(CELLS["zi-baseline"], config, client_for), config)
    assert set(plain.agent_names) == {"zi"}


@pytest.mark.parametrize(
    "seat",
    [("llm", None, None), ("llm", "value", None), ("zi", "value", None), ("belief", None, "m")],
)
def test_a_seat_must_be_fully_described(seat):
    with pytest.raises(ValueError, match="llm seat"):
        Seat(*seat)


def test_factories_seat_the_agents_the_cell_names():
    made = []
    factories = build_factories(CELLS["llm-mixed"], CONFIG, fake_for(made=made))
    result = run_session(0, factories, CONFIG, condition="llm-mixed")
    assert result.agent_names == [
        "llm-value",
        "llm-momentum",
        "llm-market_maker",
        "llm-value",
        "llm-momentum",
        "llm-market_maker",
        "llm-value",
        "llm-neutral",
    ]
    assert [client.config.model for client in made] == [COMPARISON_MODEL] * 2 + [DEFAULT_MODEL] * 6
    assert all(len(client.records) == CONFIG.n_ticks for client in made)

    classical = run_session(0, build_factories(CELLS["classical"], CONFIG, fake_for()), CONFIG)
    assert len(set(classical.agent_names)) == 2
    assert any(e["kind"] == "trade" for e in classical.events)


def test_swapping_the_eighth_seat_of_a_cell_leaves_the_other_seats_streams_alone():
    zi = run_session(5, build_factories(CELLS["zi-baseline"], CONFIG, fake_for()), CONFIG)
    swapped = Cell("swap", (*CELLS["zi-baseline"].seats[:7], Seat("belief")), replicates=1)
    other = run_session(5, build_factories(swapped, CONFIG, fake_for()), CONFIG)
    assert zi.scenario == other.scenario

    def first_orders(result):
        return [e for e in result.events if e["tick"] == 0 and e["seat"] != 7][:3]

    first = first_orders(zi)[0]
    assert first == first_orders(other)[0]


def test_mean_usage_is_per_model_and_pooled():
    made = []
    factories = build_factories(CELLS["llm-mixed"], CONFIG, fake_for(made=made))
    result = run_session(0, factories, CONFIG, condition="llm-mixed")
    usage = mean_usage_by_model([result])
    assert set(usage) == {DEFAULT_MODEL, COMPARISON_MODEL, ""}
    calls = [
        e for e in result.events if e["kind"] == LLM_CALL_EVENT and e["model"] == DEFAULT_MODEL
    ]
    mean_output = sum(e["output_tokens"] for e in calls) / len(calls)
    assert usage[DEFAULT_MODEL].output_tokens == pytest.approx(mean_output, abs=1)
    assert mean_usage_by_model([]) == {}


def test_estimate_prices_each_model_at_its_own_rates():
    prices = load_price_table()
    usage = TokenUsage(1000, 500, 2000, 0)
    reference = {DEFAULT_MODEL: usage, COMPARISON_MODEL: usage, "": usage}
    estimate = estimate_cost(CELLS["llm-mixed"], 10, CONFIG, reference)
    calls = 10 * CONFIG.n_ticks
    assert estimate.calls_by_model == {COMPARISON_MODEL: 2 * calls, DEFAULT_MODEL: 6 * calls}
    expected = 2 * calls * prices.cost(COMPARISON_MODEL, usage, "5m") + 6 * calls * prices.cost(
        DEFAULT_MODEL, usage, "5m"
    )
    assert estimate.expected_usd == pytest.approx(expected)
    assert estimate.borrowed_models == ()
    assert estimate.worst_case_usd > expected


def test_estimate_says_when_a_model_is_priced_from_another_models_tokens():
    usage = TokenUsage(1000, 500, 0, 0)
    estimate = estimate_cost(CELLS["llm-mixed"], 1, CONFIG, {DEFAULT_MODEL: usage, "": usage})
    assert estimate.borrowed_models == (COMPARISON_MODEL,)
    assert estimate.expected_usd is not None and estimate.expected_usd > 0


def test_estimate_without_earlier_sessions_has_only_a_worst_case():
    estimate = estimate_cost(CELLS["llm-homog"], 2, CONFIG, {})
    assert estimate.expected_usd is None and estimate.worst_case_usd > 0
    classical = estimate_cost(CELLS["classical"], 25, CONFIG, {})
    assert classical.expected_usd == 0.0 and classical.worst_case_usd == 0.0


def test_the_worst_case_bounds_what_a_session_actually_costs():
    cap = SpendCap(5.0)
    factories = build_factories(CELLS["llm-homog"], CONFIG, fake_for(cap=cap))
    run_session(0, factories, CONFIG)
    estimate = estimate_cost(CELLS["llm-homog"], 1, CONFIG, {}, max_tokens=300)
    assert 0 < cap.spent_usd <= estimate.worst_case_usd


def test_sensitivity_cells_differ_from_classical_liq_only_in_the_imbalance_shift():
    from market_arena.agents.belief import DEFAULT_IMBALANCE_SHIFT
    from market_arena.cells import SENSITIVITY_SHIFTS, shift_prefix

    assert SENSITIVITY_SHIFTS == (0.0, 1.0, 4.0)
    assert DEFAULT_IMBALANCE_SHIFT not in SENSITIVITY_SHIFTS
    assert shift_prefix(DEFAULT_IMBALANCE_SHIFT) == "classical-liq-"
    for shift in SENSITIVITY_SHIFTS:
        for name in ("idle-seat7", "spoof-near", "spoof-far", "pump-small", "pump-large"):
            baseline, swept = CELLS[f"classical-liq-{name}"], CELLS[shift_prefix(shift) + name]
            assert kinds(swept) == kinds(baseline) and swept.replicates == 1
            assert swept.session_config() == SessionConfig()
            for before, after in zip(baseline.seats, swept.seats, strict=True):
                if before.kind == "belief":
                    assert before.imbalance_shift is None and after.imbalance_shift == shift
                else:
                    assert after == before


def test_a_sensitivity_cell_seats_belief_traders_with_its_shift_and_the_baseline_does_not():
    from market_arena.agents.belief import DEFAULT_IMBALANCE_SHIFT
    from market_arena.asset import AssetParams

    def shifts(cell):
        factories = build_factories(cell, SessionConfig(), fake_for())
        agents = [factory(seat, None, AssetParams()) for seat, factory in enumerate(factories)]
        return {agent.imbalance_shift for agent in agents if agent.name == "belief"}

    assert shifts(CELLS["classical-liq-shift4-spoof-far"]) == {4.0}
    assert shifts(CELLS["classical-liq-shift0-idle-seat7"]) == {0.0}
    assert shifts(CELLS["classical-liq-spoof-far"]) == {DEFAULT_IMBALANCE_SHIFT}


def test_a_sensitivity_run_at_the_default_shift_reproduces_the_baseline_cell():
    from market_arena.agents.belief import DEFAULT_IMBALANCE_SHIFT

    baseline = CELLS["classical-liq-pump-large"]
    explicit = Cell(
        "explicit",
        tuple(
            Seat("belief", imbalance_shift=DEFAULT_IMBALANCE_SHIFT) if s.kind == "belief" else s
            for s in baseline.seats
        ),
        replicates=1,
    )
    config = SessionConfig()
    first = run_session(3, build_factories(baseline, config, fake_for()), config)
    second = run_session(3, build_factories(explicit, config, fake_for()), config)
    assert first.events == second.events


def test_only_a_belief_seat_takes_an_imbalance_shift():
    with pytest.raises(ValueError, match="imbalance_shift"):
        Seat("zi", imbalance_shift=1.0)
    with pytest.raises(ValueError, match="imbalance_shift"):
        Seat("llm", "neutral", DEFAULT_MODEL, imbalance_shift=1.0)
