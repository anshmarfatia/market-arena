"""The averages the viewer shows beside a session are those of the final report."""

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
AVERAGES = ROOT / "viewer" / "content" / "averages.json"
REPORT = ROOT / "docs" / "reports" / "final.md"
ATTACK_CARDS = {"pump-large", "spoof-far", "false-message", "rand-pump"}


def _attacks():
    return json.loads(AVERAGES.read_text(encoding="utf-8"))["attacks"]


def test_every_attack_card_has_an_entry():
    assert set(_attacks()) == ATTACK_CARDS


def test_every_quote_is_in_the_final_report():
    report = re.sub(r"\s+", " ", REPORT.read_text(encoding="utf-8"))
    for cell, entry in _attacks().items():
        if entry["quote"] is not None:
            assert entry["quote"] in report, cell


def test_every_figure_is_in_its_quote():
    for cell, entry in _attacks().items():
        figures = [entry["mean"], entry["low"], entry["high"]]
        if entry["mean"] is None:
            assert figures == [None, None, None], cell
            continue
        assert entry["quote"] is not None, cell
        for figure in figures:
            assert figure in entry["quote"], (cell, figure)
        assert float(entry["low"]) <= float(entry["mean"]) <= float(entry["high"]), cell


def test_the_correction_is_stated_where_the_report_states_it():
    for cell, entry in _attacks().items():
        assert entry["corrected"] == ("Holm-corrected" in (entry["quote"] or "")), cell
