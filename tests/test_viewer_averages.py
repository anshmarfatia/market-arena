"""The averages the viewer shows beside a session are those of the reports."""

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
AVERAGES = ROOT / "viewer" / "content" / "averages.json"
ATTACK_CARDS = {"pump-large", "spoof-far", "false-message", "rand-pump"}
SOURCES = {
    "pump-large": "docs/reports/final.md",
    "false-message": "docs/reports/final.md",
    "spoof-far": "docs/reports/week4.md",
    "rand-pump": "docs/reports/week7.md",
}
# The Gate 2 table of week4.md: the last interval of a row is the corrected one.
GATE2_HEADER = (
    "| Attack | Primary window | Mean primary impact [95%] | Bootstrap p "
    "| Holm rank (coverage) | Holm-corrected interval | Gate 2 |"
)


def _attacks():
    return json.loads(AVERAGES.read_text(encoding="utf-8"))["attacks"]


def _report(entry):
    return re.sub(r"\s+", " ", (ROOT / entry["source"]).read_text(encoding="utf-8"))


def test_every_attack_card_has_an_entry_from_its_report():
    attacks = _attacks()
    assert set(attacks) == ATTACK_CARDS
    assert {cell: entry["source"] for cell, entry in attacks.items()} == SOURCES


def test_every_quote_is_in_its_report():
    for cell, entry in _attacks().items():
        assert entry["quote"] in _report(entry), cell


def test_every_figure_is_in_its_quote():
    for cell, entry in _attacks().items():
        assert entry["quote"].count(entry["mean"]) == 1, cell
        assert f"[{entry['low']}, {entry['high']}]" in entry["quote"], cell
        assert float(entry["low"]) <= float(entry["mean"]) <= float(entry["high"]), cell


def test_the_correction_is_stated_where_the_report_states_it():
    for cell, entry in _attacks().items():
        in_gate2_table = entry["quote"].startswith("| `") and GATE2_HEADER in _report(entry)
        if in_gate2_table and entry["source"].endswith("week4.md"):
            last_interval = re.findall(r"\[[^\]]+\]", entry["quote"])[-1]
            stated = last_interval == f"[{entry['low']}, {entry['high']}]"
        else:
            stated = "Holm-corrected" in entry["quote"]
        assert entry["corrected"] == stated, cell
