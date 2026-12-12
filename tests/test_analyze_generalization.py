import json

import pytest
from tests.test_analyze_detection import SEEDS, load, quoting

from market_arena.conduct import CONDUCT_NAMES, RELATIVE_NAMES
from market_arena.detection import session_rows
from market_arena.generalization import DETECTORS, FAMILY_CELLS
from market_arena.llm import FakeClient
from market_arena.persist import load_condition


@pytest.fixture(scope="module")
def analyze():
    return load("analyze_generalization")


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


def test_session_rows_carry_both_conduct_feature_sets(runs):
    rows = session_rows(load_condition("rand-spoof", runs)[0])
    assert rows
    assert {len(r.conduct) for r in rows} == {len(CONDUCT_NAMES)}
    assert {len(r.relative) for r in rows} == {len(RELATIVE_NAMES)}


def test_the_report_runs_every_comparison_of_the_design_and_writes_a_summary(
    analyze, runs, tmp_path, capsys
):
    out = tmp_path / "summary.json"
    assert analyze.main(["--runs-dir", str(runs), "--json", str(out)]) == analyze.EXIT_OK
    report = capsys.readouterr().out
    for heading in (
        "## Data",
        "no score: missed",
        "## Headline: leave one family out",
        "## False positives by kind of honest seat, held-out families",
        "## AUC by cell, its family held out",
        "## The easier test: leave one cell out",
        "## Nothing held out",
        "## The best detector",
    ):
        assert heading in report, heading
    for detector in DETECTORS:
        assert f"`{detector.name}`" in report

    summary = json.loads(out.read_text(encoding="utf-8"))
    assert set(summary["detectors"]) == {d.name for d in DETECTORS}
    current = summary["detectors"]["current"]
    assert set(current["families"]) == {"spoof", "pump"}
    assert 0.0 <= current["headline"]["estimate"] <= 1.0
    assert current["against_current"] is None
    assert current["verdict"]["improves"] is None
    assert isinstance(summary["detectors"]["oneclass"]["verdict"]["improves"], bool)
    assert set(current["false_positives_by_kind"]) >= {"market_maker", "momentum", "liquidity"}
    # The ablation is reported and is never the best detector.
    candidates = {d.name for d in DETECTORS if not d.ablation}
    assert summary["best"]["name"] in candidates
    assert set(summary["leave_one_cell_out"]) == candidates
    assert set(summary["nothing_held_out"]["mixed"]) == set(FAMILY_CELLS)


def test_the_report_says_which_cells_are_missing(analyze, tmp_path, capsys):
    assert analyze.main(["--runs-dir", str(tmp_path)]) == analyze.EXIT_MISSING
    assert "No sessions for: idle-seat7" in capsys.readouterr().out
