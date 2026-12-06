import importlib.util
import json
from pathlib import Path

import pytest

from market_arena.llm import FakeClient

SCRIPTS = Path(__file__).parent.parent / "scripts"
ATTACKS = ("spoof-near", "spoof-far", "pump-small", "pump-large")
PREFIXES = ("classical-liq-", "classical-liq-shift0-", "classical-liq-shift4-")


def load(name):
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def analyze():
    return load("analyze_sensitivity")


def waiting(system, user):
    return json.dumps({"reasoning": "Wait.", "actions": []})


def run(run_cell, cell, seeds, root):
    status = run_cell.main(
        ["--cell", cell, "--seeds", seeds, "--runs-dir", str(root), "--cap-usd", "5", "--yes"],
        make_client=lambda config, cap: FakeClient(config, cap, waiting),
    )
    assert status == run_cell.EXIT_OK


@pytest.fixture(scope="module")
def runs(tmp_path_factory):
    """The classical cells at shifts 0, 2 and 4 on a few seeds; shift 1 is missing."""
    root = tmp_path_factory.mktemp("runs")
    run_cell = load("run_cell")
    for prefix in PREFIXES:
        for cell in ("idle-seat7", *ATTACKS):
            run(run_cell, prefix + cell, "0-5", root)
    return root


def arguments(runs, *extra):
    return ["--runs-dir", str(runs), "--seeds", "0-5", "--llm-seeds", "0-1", *extra]


def test_the_report_has_a_column_for_each_shift_that_was_run(analyze, runs, capsys):
    assert analyze.main(arguments(runs)) == analyze.EXIT_OK
    out = capsys.readouterr().out
    assert "## Classical impact by imbalance shift, mid-quotes" in out
    assert "## Change in impact from shift 0, paired by seed" in out
    assert "| attack | window | shift 0 | shift 2 (baseline) | shift 4 |" in out
    assert "shift 1" not in out
    assert "LLM impact minus classical" not in out
    for attack in ATTACKS:
        assert f"`{attack}`" in out


def test_the_llm_comparison_appears_once_the_llm_cells_exist(analyze, runs, capsys):
    run_cell = load("run_cell")
    for cell in ("idle-seat7", "pump-large"):
        run(run_cell, cell, "0-1", runs)
    assert analyze.main(arguments(runs)) == analyze.EXIT_OK
    out = capsys.readouterr().out
    assert "## LLM impact minus classical impact by imbalance shift" in out
    assert "| attack | LLM impact | shift 0 | shift 2 (baseline) | shift 4 |" in out


def test_the_json_record_matches_the_impact_module(analyze, runs, tmp_path):
    from market_arena.impact import PUMP_WINDOW, describe, impacts_by_seed
    from market_arena.persist import load_condition

    path = tmp_path / "out.json"
    assert analyze.main(arguments(runs, "--json", str(path))) == analyze.EXIT_OK
    record = json.loads(path.read_text(encoding="utf-8"))
    assert record["shifts"] == [0.0, 2.0, 4.0]
    expected = describe(
        impacts_by_seed(
            load_condition("classical-liq-shift4-pump-large", runs),
            load_condition("classical-liq-shift4-idle-seat7", runs),
            PUMP_WINDOW,
            "mid",
            (0,),
        )
    ).mean
    got = record["impact"]["mid"]["pump-large"]["4"]
    assert got["estimate"] == pytest.approx(expected.estimate)
    assert set(record["change_from_no_response"]["pump-large"]) == {"2", "4"}


def test_a_shift_of_zero_leaves_the_far_spoof_without_effect(analyze, runs):
    """With no response to depth, bids behind the best bid move nobody."""
    impacts = analyze.classical_impacts(range(6), str(runs))
    assert set(impacts[0.0]["spoof-far"]["others"].values()) == {0.0}
    assert any(value != 0.0 for value in impacts[4.0]["spoof-far"]["others"].values())


def test_no_sessions_is_reported_not_raised(analyze, tmp_path, capsys):
    assert analyze.main(["--runs-dir", str(tmp_path)]) == analyze.EXIT_NOTHING
    assert "no classical attack cell" in capsys.readouterr().out
