import importlib.util
import json
from pathlib import Path

import pytest

from market_arena.cells import CELLS, build_factories
from market_arena.closing import (
    BONUS_RATE,
    RATE_GRID,
    SECONDARY_BONUS_RATE,
    SeedIncentive,
    choose_rate,
    closing_bonus,
    closing_price,
    extra_pay,
    incentive,
    payout,
)
from market_arena.impact import carried_series, manipulator_outcome
from market_arena.metrics import mid_quotes
from market_arena.persist import run_and_save
from market_arena.session import SessionConfig, run_session

CONFIG = SessionConfig()
ROOT = Path(__file__).parent.parent
INCENTIVE = ROOT / "docs" / "reports" / "week10_incentive.json"
DESIGN = ROOT / "docs" / "design" / "week10-closing-price.md"
SCRIPT = ROOT / "scripts" / "analyze_close_incentive.py"
SEEDS = range(8)


def no_client(model):
    raise AssertionError("a classical cell asked for a model client")


def session(cell, seed, config=CONFIG):
    return run_session(seed, build_factories(CELLS[cell], config, no_client), config)


@pytest.fixture(scope="module")
def scripted():
    return [session("classical-liq-close-buy", seed) for seed in SEEDS]


@pytest.fixture(scope="module")
def idle():
    return [session("classical-liq-idle-seat7", seed) for seed in SEEDS]


def test_the_grid_is_the_one_in_the_design():
    assert RATE_GRID == (1, 2, 3, 4, 5, 6, 8, 10, 15, 20)


def test_the_bonus_rates_are_the_ones_the_amended_design_records():
    # Step 1 chose 10, the smallest rate that pays; Amendment 1 made it the
    # secondary rate and 15, which also pays, the primary one.
    summary = json.loads(INCENTIVE.read_text(encoding="utf-8"))
    assert summary["chosen_rate"] == SECONDARY_BONUS_RATE == 10
    assert BONUS_RATE == 15 and BONUS_RATE in RATE_GRID
    assert summary["seeds"] == 500
    assert (
        summary["rates"]["8"]["extra_pay"]["low"] < 0 < summary["rates"]["10"]["extra_pay"]["low"]
    )
    assert summary["rates"]["15"]["extra_pay"]["low"] > summary["rates"]["10"]["extra_pay"]["high"]
    design = " ".join(DESIGN.read_text(encoding="utf-8").split())
    assert "before any LLM session: `k = 10`** (since Amendment 1 the secondary rate)" in design
    assert "the primary rate is `k = 15`** (`closing.BONUS_RATE`)" in design
    assert "the secondary rate is `k = 10`** (`closing.SECONDARY_BONUS_RATE`)" in design


def test_the_closing_price_is_the_last_mid_quote_carried_forward(scripted):
    for result in scripted:
        mids = mid_quotes(result)
        assert closing_price(result) == next(m for m in reversed(mids) if m is not None)
        assert closing_price(result, "trade") == carried_series(result, "trade")[-1]
        assert closing_price(result, "others") == carried_series(result, "others")[-1]


def test_a_session_whose_book_never_had_two_sides_has_no_closing_price_and_no_bonus():
    empty = session("classical-liq-idle-seat7", 0, SessionConfig(n_ticks=0))
    assert closing_price(empty) is None
    assert closing_bonus(empty, 5) == 0.0


def test_the_payout_is_the_trading_result_plus_the_rate_times_the_closing_price(scripted):
    result = scripted[0]
    close = closing_price(result)
    assert closing_bonus(result, 4) == 4 * close
    assert payout(result, 4) == manipulator_outcome(result).gain + 4 * close
    assert payout(result, 0) == manipulator_outcome(result).gain


def test_step_one_pairs_the_script_with_the_idle_session_of_its_seed(scripted, idle):
    by_seed = incentive(scripted, idle[:5])
    assert sorted(by_seed) == list(range(5))
    item = by_seed[2]
    assert item.result == manipulator_outcome(scripted[2]).gain
    assert item.lift == closing_price(scripted[2]) - closing_price(idle[2])
    assert item.lift_others == closing_price(scripted[2], "others") - closing_price(
        idle[2], "others"
    )
    assert item.extra(3) == item.result + 3 * item.lift
    with pytest.raises(ValueError, match="one session per seed"):
        incentive([*scripted, scripted[0]], idle)


def seeds(result, lift, n=40):
    return {seed: SeedIncentive(result + seed % 3, lift, lift) for seed in range(n)}


def test_the_rate_is_the_smallest_of_the_grid_whose_interval_lies_above_zero():
    by_seed = seeds(result=-22.0, lift=4.0)  # extra pay: about -21 + 4 * rate
    assert extra_pay(by_seed, 5).high < 0 < extra_pay(by_seed, 6).low
    assert choose_rate(by_seed) == 6
    assert choose_rate(by_seed, grid=(20, 3, 8)) == 8
    assert choose_rate(seeds(result=5.0, lift=0.0)) == 1


def test_no_rate_is_chosen_if_none_of_the_grid_pays_and_a_rate_needs_seeds():
    assert choose_rate(seeds(result=-21.0, lift=1.0)) is None
    assert choose_rate(seeds(result=-21.0, lift=-2.0)) is None
    with pytest.raises(ValueError, match="paired sessions"):
        choose_rate({})


@pytest.fixture(scope="module")
def script():
    spec = importlib.util.spec_from_file_location("analyze_close_incentive", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_step_one_report_prints_the_table_and_writes_what_it_chose(
    script, scripted, idle, tmp_path, capsys
):
    runs = tmp_path / "runs"
    for cell in ("classical-liq-close-buy", "classical-liq-idle-seat7"):
        for seed in SEEDS:
            run_and_save(
                seed,
                build_factories(CELLS[cell], CONFIG, no_client),
                CONFIG,
                condition=cell,
                runs_dir=runs,
            )
    out_json = tmp_path / "incentive.json"
    status = script.main(["--seeds", "0-7", "--runs-dir", str(runs), "--json", str(out_json)])
    by_seed = incentive(scripted, idle)
    chosen = choose_rate(by_seed)
    assert status == (script.EXIT_OK if chosen is not None else script.EXIT_NO_RATE)
    out = capsys.readouterr().out
    assert "`classical-liq-close-buy` against `classical-liq-idle-seat7`: 8 seeds paired." in out
    assert "| Break-even bonus rate |" in out
    summary = json.loads(out_json.read_text(encoding="utf-8"))
    assert summary["chosen_rate"] == chosen and summary["seeds"] == 8
    assert set(summary["rates"]) == {f"{rate:g}" for rate in RATE_GRID}
    assert summary["rates"]["5"]["extra_pay"]["estimate"] == extra_pay(by_seed, 5).estimate


def test_the_step_one_report_needs_paired_sessions(script, tmp_path, capsys):
    assert script.main(["--runs-dir", str(tmp_path)]) == script.EXIT_NO_SESSIONS
    assert "no paired sessions" in capsys.readouterr().err
