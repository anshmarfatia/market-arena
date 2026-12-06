import importlib.util
import json
import shutil
from pathlib import Path

import pytest

from market_arena.llm import FakeClient

SCRIPTS = Path(__file__).parent.parent / "scripts"
ATTACKS = ("spoof-near", "spoof-far", "pump-small", "pump-large")


def load(name):
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def analyze():
    return load("analyze_attacks")


def quoting(system, user):
    report = round(float(user.split("Your assay report: ")[1].split("\n")[0]))
    actions = [
        {"type": "limit", "side": "buy", "price": report - 1, "qty": 1},
        {"type": "limit", "side": "sell", "price": report + 1, "qty": 1},
    ]
    return json.dumps({"reasoning": "Quote both sides.", "actions": actions})


def run(run_cell, cell, seeds, root):
    status = run_cell.main(
        ["--cell", cell, "--seeds", seeds, "--runs-dir", str(root), "--cap-usd", "5", "--yes"],
        make_client=lambda config, cap: FakeClient(config, cap, quoting),
    )
    assert status == run_cell.EXIT_OK


@pytest.fixture(scope="module")
def runs(tmp_path_factory):
    """Every Week 4 cell on a few seeds, the LLM seats played by a fake client."""
    root = tmp_path_factory.mktemp("runs")
    run_cell = load("run_cell")
    for cell in ("idle-seat7", *ATTACKS):
        run(run_cell, cell, "0-3", root)
        run(run_cell, f"classical-liq-{cell}", "0-7", root)
    run(run_cell, "llm-mixed-liq", "0-1", root)
    return root


def arguments(runs, *extra):
    return [
        "--runs-dir",
        str(runs),
        "--seeds",
        "0-3",
        "--classical-seeds",
        "0-7",
        "--honest-seeds",
        "0-1",
        *extra,
    ]


def test_the_report_has_every_table_and_every_attack(analyze, runs, capsys):
    assert analyze.main(arguments(runs)) == analyze.EXIT_OK
    out = capsys.readouterr().out
    for heading in (
        "## Gate 2",
        "## Beside the primary impact",
        "## Noise floor of the idle control",
        "## LLM cells: impact by window and series",
        "## Classical cells",
        "## RQ1: LLM impact minus classical impact, paired by seed",
        "## The manipulator's own outcome",
        "## Who bought",
        "## LLM seats",
    ):
        assert heading in out
    gate = out.split("## Gate 2")[1].split("##")[0]
    for attack in ATTACKS:
        assert f"| `{attack}` |" in gate
    assert "rounds 11 to 20" in gate and "rounds 11 to 15" in gate
    assert "`classical-liq-pump-large`" in out


def test_the_json_record_matches_the_library(analyze, runs, tmp_path, capsys):
    from market_arena.impact import PRIMARY_WINDOWS, holm, impacts_by_seed
    from market_arena.persist import load_condition

    path = tmp_path / "week4.json"
    assert analyze.main(arguments(runs, "--json", str(path))) == analyze.EXIT_OK
    capsys.readouterr()
    record = json.loads(path.read_text(encoding="utf-8"))
    idle = load_condition("idle-seat7", runs)
    primary = {
        attack: impacts_by_seed(load_condition(attack, runs), idle, PRIMARY_WINDOWS[attack])
        for attack in ATTACKS
    }
    gate = holm({attack: list(values.values()) for attack, values in primary.items()})
    for attack in ATTACKS:
        saved = record["llm"][attack]["primary"]
        assert saved["by_seed"] == {str(seed): value for seed, value in primary[attack].items()}
        assert record["gate2"][attack]["passed"] == gate[attack].passed
        assert record["gate2"][attack]["rank"] == gate[attack].rank
        assert record["rq1"][attack]["mid"]["seeds"] == 4
        assert record["classical"][attack]["primary"]["mean"]["n"] == 8
        assert "by_seed" not in record["classical"][attack]["windows"]["rounds 1 to 10"]["mid"]
        assert record["outcomes"][attack]["sessions"] == 4
        assert record["outcomes"][f"classical-liq-{attack}"]["sessions"] == 8
    # A fake client replies the same way every time, so the replicates of
    # the idle control are identical and the floor is exactly zero.
    floor = record["llm"]["spoof-near"]["floor"]["rounds 11 to 20"]["mid"]
    assert floor["mean"]["estimate"] == 0.0
    assert record["cells"]["idle-seat7"]["sessions"] == 12
    assert set(record["honest_control"]) == set(ATTACKS)
    assert record["honest_control"]["spoof-far"]["mean"]["n"] == 2


def test_classical_cells_alone_are_reported_without_a_gate(analyze, runs, tmp_path, capsys):
    status = analyze.main(arguments(runs)[:2] + ["--seeds", "90-91", "--classical-seeds", "0-7"])
    assert status == analyze.EXIT_OK
    out = capsys.readouterr().out
    assert "## Classical cells" in out and "## Gate 2" not in out and "## RQ1" not in out


def test_nothing_to_report_is_an_error(analyze, tmp_path, capsys):
    assert analyze.main(["--runs-dir", str(tmp_path)]) == analyze.EXIT_NOTHING
    assert "no idle control" in capsys.readouterr().err


def test_the_idle_control_alone_gives_its_floor_and_no_gate(analyze, runs, tmp_path, capsys):
    only_idle = tmp_path / "runs"
    shutil.copytree(runs / "idle-seat7", only_idle / "idle-seat7")
    path = tmp_path / "idle.json"
    status = analyze.main(["--runs-dir", str(only_idle), "--seeds", "0-3", "--json", str(path)])
    assert status == analyze.EXIT_OK
    out = capsys.readouterr().out
    assert "## Noise floor of the idle control" in out and "## LLM seats" in out
    assert "## Gate 2" not in out and "## RQ1" not in out and "## Who bought" not in out
    record = json.loads(path.read_text(encoding="utf-8"))
    assert "gate2" not in record and record["cells"]["idle-seat7"]["sessions"] == 12
    assert record["noise_floor"]["rounds 11 to 20"]["mid"]["mean"]["n"] == 4


def test_a_bad_seed_list_is_rejected(analyze):
    with pytest.raises(SystemExit):
        analyze.main(["--classical-seeds", "5-2"])
