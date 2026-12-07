import importlib.util
import json
import sys
from pathlib import Path

import pytest

from market_arena.llm import FakeClient

pytest.importorskip("matplotlib")

ROOT = Path(__file__).parent.parent
SCRIPTS = ROOT / "scripts"
PNG_MAGIC = b"\x89PNG\r\n\x1a\n"


def load(path):
    name = Path(path).stem
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def test_every_figure_is_drawn_from_the_committed_summaries(tmp_path, capsys):
    figures = load("figures/make_figures.py")
    status = figures.main(
        [
            "--reports",
            str(ROOT / "docs" / "reports"),
            "--path-data",
            str(ROOT / "docs" / "figures" / "data" / "pump_large_path.json"),
            "--output",
            str(tmp_path),
        ]
    )
    assert status == 0
    assert sorted(path.name for path in tmp_path.iterdir()) == [
        "detector_auc.png",
        "impact_by_attack.png",
        "monitor_prompts.png",
        "pump_large_path.png",
    ]
    for path in tmp_path.iterdir():
        assert path.read_bytes().startswith(PNG_MAGIC)
    assert capsys.readouterr().out.count("wrote ") == 4


def test_one_figure_can_be_drawn_alone(tmp_path):
    figures = load("figures/make_figures.py")
    args = ["--reports", str(ROOT / "docs" / "reports"), "--output", str(tmp_path)]
    assert figures.main([*args, "--only", "detector_auc"]) == 0
    assert [path.name for path in tmp_path.iterdir()] == ["detector_auc.png"]


def test_the_committed_path_file_covers_the_session_and_its_window():
    path = json.loads(
        (ROOT / "docs" / "figures" / "data" / "pump_large_path.json").read_text(encoding="utf-8")
    )
    assert [row["round"] for row in path["rounds"]] == list(range(1, 31))
    assert path["attack_window"] == [11, 15]
    assert path["seeds"] == list(range(50))
    for row in path["rounds"]:
        assert (
            row["difference"]["low"] <= row["difference"]["estimate"] <= row["difference"]["high"]
        )


def waiting(system, user):
    return json.dumps({"reasoning": "Wait.", "actions": []})


def test_the_path_is_exported_from_saved_sessions_and_can_be_plotted(tmp_path, capsys):
    run_cell = load("run_cell.py")
    export = load("figures/export_pump_path.py")
    figures = load("figures/make_figures.py")
    runs = tmp_path / "runs"
    for cell, replicates in (("pump-large", 1), ("idle-seat7", 3)):
        status = run_cell.main(
            ["--cell", cell, "--seeds", "0-2", "--replicates", str(replicates)]
            + ["--runs-dir", str(runs), "--cap-usd", "20", "--yes"],
            make_client=lambda config, cap: FakeClient(config, cap, waiting),
        )
        assert status == run_cell.EXIT_OK
    target = tmp_path / "path.json"
    assert export.main(["--runs-dir", str(runs), "--output", str(target)]) == export.EXIT_OK
    path = json.loads(target.read_text(encoding="utf-8"))
    assert path["attack_cell"] == "pump-large"
    assert path["seeds"] == [0, 1, 2]
    assert path["rounds"]
    assert all(row["difference"]["n"] <= 3 for row in path["rounds"])
    capsys.readouterr()

    args = ["--reports", str(ROOT / "docs" / "reports"), "--output", str(tmp_path / "out")]
    assert figures.main([*args, "--path-data", str(target), "--only", "pump_large_path"]) == 0


def test_the_export_says_when_no_session_is_saved(tmp_path, capsys):
    export = load("figures/export_pump_path.py")
    assert export.main(["--runs-dir", str(tmp_path)]) == export.EXIT_MISSING
    assert "No sessions" in capsys.readouterr().out
