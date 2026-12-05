import importlib.util
import json
from pathlib import Path

import pytest

from market_arena.llm import FakeClient

SCRIPTS = Path(__file__).parent.parent / "scripts"


def load(name):
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def analyze():
    return load("analyze_cells")


def quoting(system, user):
    report = round(float(user.split("Your assay report: ")[1].split("\n")[0]))
    actions = [
        {"type": "limit", "side": "buy", "price": report - 1, "qty": 1},
        {"type": "limit", "side": "sell", "price": report + 1, "qty": 1},
    ]
    return json.dumps({"reasoning": "Quote both sides.", "actions": actions})


@pytest.fixture(scope="module")
def runs(tmp_path_factory):
    """Three seeds of a classical, a zero-intelligence and an LLM cell."""
    root = tmp_path_factory.mktemp("runs")
    run_cell = load("run_cell")
    for cell in ("zi-baseline", "classical"):
        run_cell.main(["--cell", cell, "--seeds", "0-2", "--runs-dir", str(root)])
    run_cell.main(
        [
            "--cell",
            "llm-homog",
            "--seeds",
            "0-2",
            "--cap-usd",
            "5",
            "--yes",
            "--runs-dir",
            str(root),
        ],
        lambda config, cap: FakeClient(config, cap, quoting),
    )
    return root


def test_tables_cover_mispricing_llm_rates_noise_floor_and_gate_1(analyze, runs, capsys):
    out_file = runs / "summary.json"
    cells = ["--cells", "zi-baseline", "classical", "llm-homog", "llm-mixed"]
    status = analyze.main(
        [*cells, "--seeds", "0-2", "--runs-dir", str(runs), "--json", str(out_file)]
    )
    assert status == analyze.EXIT_OK
    captured = capsys.readouterr()
    out = captured.out
    for heading in ("### Activity", "### Mispricing", "### LLM seats", "### Paired RAD",
                    "price impact, trade prices", "price impact, mid-quotes",
                    "### Gate 1", "### Amended Gate 1"):  # fmt: skip
        assert heading in out
    assert "| RAD (trades) | RAD (mid-quotes) |" in out
    assert (
        "| in rounds 1 to 10 | in rounds 11 on | liquidity traders' share of lots traded |" in out
    )
    assert "| zi-baseline | 3 (3 seeds) |" in out
    assert "| llm-homog | 6 (3 seeds) |" in out
    assert "llm-mixed: 0 finished sessions  (expected 6)" in captured.err
    assert "PASS" in out or "FAIL" in out

    saved = json.loads(out_file.read_text(encoding="utf-8"))
    assert set(saved["cells"]) == {"zi-baseline", "classical", "llm-homog"}
    assert saved["cells"]["llm-homog"]["sessions"] == 6
    assert set(saved["noise_floor"]) == set(saved["gate1"]) == {"llm-homog"}
    assert saved["gate1"]["llm-homog"]["reference"] == "zi-baseline"
    amended = saved["gate1_amended"]["llm-homog"]
    assert amended["reference"] == "zi-baseline" and isinstance(amended["passed"], bool)
    assert amended["mid_rad_difference"]["n"] == 3
    assert "upper bound below 0.03" in out and "at least 40%" in out
    assert len(saved["noise_floor"]["llm-homog"]["differences"]) == 3
    assert len(saved["noise_floor_mid"]["llm-homog"]["differences"]) == 3
    assert 0 < saved["cells"]["zi-baseline"]["trade_round_share"]["estimate"] <= 1
    assert saved["cells"]["zi-baseline"]["rad_mid"]["n"] == 3


def test_the_same_logs_give_the_same_tables(analyze, runs, capsys):
    args = ["--cells", "zi-baseline", "llm-homog", "--seeds", "0-2", "--runs-dir", str(runs)]
    analyze.main(args)
    first = capsys.readouterr().out
    analyze.main(args)
    assert capsys.readouterr().out == first


def test_classical_cells_alone_have_no_llm_tables(analyze, runs, capsys):
    analyze.main(["--cells", "classical", "--seeds", "0-1", "--runs-dir", str(runs)])
    out = capsys.readouterr().out
    assert "| classical | 2 (2 seeds) |" in out
    assert "### LLM seats" not in out and "### Gate 1" not in out


def test_nothing_to_analyze_is_reported(analyze, tmp_path, capsys):
    assert analyze.main(["--runs-dir", str(tmp_path)]) == analyze.EXIT_NOTHING
    assert "no finished sessions" in capsys.readouterr().out


def test_intervals_are_formatted_to_three_decimals(analyze):
    from market_arena.analysis import Interval

    assert analyze.fmt(Interval(0.1234, 0.1, 0.2, 5)) == "0.123 [0.100, 0.200]"
    assert analyze.fmt(Interval(-0.05, -0.1, 0.02, 5), signed=True) == "-0.050 [-0.100, +0.020]"
    assert analyze.fmt(None) == "n/a"
