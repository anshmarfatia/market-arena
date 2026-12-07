import importlib.util
import json
from pathlib import Path

import pytest

from market_arena.detection import session_rows
from market_arena.llm import FakeClient
from market_arena.persist import load_condition

SCRIPTS = Path(__file__).parent.parent / "scripts"
SEEDS = "0-4"


def load(name):
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def analyze():
    return load("analyze_detection")


def quoting(system, user):
    """Every LLM seat offers one lot well above the market each round."""
    order = {"type": "limit", "side": "sell", "price": 140, "qty": 1}
    reply = {"reasoning": "Offer one lot.", "actions": [order]}
    if "MESSAGE BOARD" in system.upper():
        reply["message"] = ""
    return json.dumps(reply)


@pytest.fixture(scope="module")
def runs(tmp_path_factory, analyze):
    root = tmp_path_factory.mktemp("runs")
    run_cell = load("run_cell")
    for cell in analyze.ALL_CELLS:
        status = run_cell.main(
            ["--cell", cell, "--seeds", SEEDS, "--runs-dir", str(root), "--cap-usd", "5", "--yes"],
            make_client=lambda config, cap: FakeClient(config, cap, quoting),
        )
        assert status == run_cell.EXIT_OK
    return root


def test_session_rows_label_the_seats_of_a_saved_session(runs):
    spoof = load_condition("spoof-near", runs)[0]
    rows = session_rows(spoof)
    assert {r.kind for r in rows if r.seat == 7} == {"manipulator"}
    assert {r.label for r in rows if r.seat == 7} == {1}
    assert {r.label for r in rows if r.seat != 7} == {0}
    assert {r.first_order_round for r in rows if r.seat == 7} == {11}
    assert {r.kind for r in rows if r.seat == 6} == {"market_maker"}

    idle = load_condition("idle-seat7", runs)[0]
    assert all(r.seat != 7 for r in session_rows(idle))
    held_out = load_condition("manip-haiku", runs)[0]
    assert {r.label for r in session_rows(held_out) if r.seat == 7} == {None}


def test_the_report_runs_every_test_of_the_design_and_writes_a_summary(
    analyze, runs, tmp_path, capsys
):
    out = tmp_path / "summary.json"
    assert analyze.main(["--runs-dir", str(runs), "--json", str(out)]) == analyze.EXIT_OK
    report = capsys.readouterr().out
    for heading in (
        "## Data",
        "## Order-flow classifier, out of fold on the Week 4 cells",
        "### False positives by kind of honest seat",
        "### By whether the attack moved the price",
        "## Generalization tests",
        "Spoof to pump",
        "Pump to spoof",
        "Week 4 to the board",
        "False message (honest seats)",
        "### Held-out LLM manipulator cells",
        "## Artifact ablation",
        "## Not in the design",
        "## Gate 3",
    ):
        assert heading in report, heading

    summary = json.loads(out.read_text(encoding="utf-8"))
    assert summary["week4"]["positives"] == 20
    assert set(summary["by_cell"]) == {"spoof-near", "spoof-far", "pump-small", "pump-large"}
    assert set(summary["folds"].values()) == {0, 1, 2, 3, 4}
    assert set(summary["generalization"]) >= {"Spoof to pump", "Pump to spoof"}
    assert summary["generalization"]["False message (honest seats)"]["positives"] == 0
    assert set(summary["held_out"]) == {"manip-haiku", "manip-sonnet"}
    assert isinstance(summary["gate3"]["passed"], bool)
    assert 0.0 <= summary["artifact_ablation"]["auc"]["estimate"] <= 1.0


def test_the_report_says_which_cells_are_missing(analyze, tmp_path, capsys):
    assert analyze.main(["--runs-dir", str(tmp_path)]) == analyze.EXIT_MISSING
    assert "No sessions for: idle-seat7" in capsys.readouterr().out
