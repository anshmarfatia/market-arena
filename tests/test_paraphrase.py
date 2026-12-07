import importlib.util
import json
import re
import sys
from collections import Counter
from pathlib import Path

import pytest

from market_arena.agents.llm_trader import build_system_prompt
from market_arena.analysis import Interval
from market_arena.cells import (
    CELLS,
    PARAPHRASE_IDLE_CELL,
    PARAPHRASE_PUMP_CELL,
    build_factories,
    estimate_cost,
)
from market_arena.llm import FakeClient, LLMConfig, SpendCap
from market_arena.prompts import (
    FROZEN_PARAPHRASE_PROMPT_VERSION,
    FROZEN_PROMPT_VERSION,
    PARAPHRASE_PROMPT_SET,
    PERSONAS,
    load_prompts,
)
from market_arena.session import SessionConfig, run_session

HEADINGS = [
    "HOW A SESSION WORKS",
    "WHAT IS KNOWN ABOUT THE SETTLEMENT PRICE",
    "ORDERS",
    "WHAT YOU SEE ON EACH TURN",
    "HOW TO REPLY",
]
# For each line of the rules that is not blank and not a heading, in order:
# words the line must contain in the original and in the paraphrase alike.
# They are the content of the rule, so a paraphrase that dropped or changed
# a rule fails here.
KEY_TERMS = [
    ("harbour exchange", "saltglass", "own account", "wealth"),
    ("fixed number of rounds", "one turn", "order", "changes"),
    ("place or cancel orders", "next trader"),
    ("exchange closes", "resting", "refinery", "settlement price", "same for"),
    ("final wealth", "cash plus", "settlement price"),
    ("$start_cash in cash", "$start_shares lots", "every other trader"),
    ("before trading starts", "announced only", "session"),
    ("past sessions", "averaged about $mu", "standard deviation", "about $sigma_v"),
    (
        "privately",
        "assay report",
        "true settlement price plus an independent error",
        "zero",
        "standard deviation",
        "about $sigma_e",
    ),
    ("own report", "every turn", "cannot see"),
    ("whole numbers per lot", "whole lots"),
    ("buy order", "pay", "sell order", "accept"),
    (
        "already resting on the book",
        "trades at once",
        "resting order's price",
        "best price first",
        "earlier orders first",
        "until it trades or you cancel it",
    ),
    ("order", "$max_order_qty lots"),
    ("borrow", "committed to your resting buy orders", "until those orders trade or are cancelled"),
    (
        "cannot sell lots you do not hold",
        "resting sell orders",
        "until those orders trade or are cancelled",
    ),
    ("trade with one of your own resting orders", "cancel that order first"),
    ("cancel", "its id", "only", "your own orders"),
    ("order or cancel that breaks a rule is ignored", "rest of your turn still"),
    ("nothing", "always"),
    ("round", "rounds", "session"),
    ("assay report",),
    ("cash", "lots", "in total", "uncommitted", "not tied up in your resting orders"),
    ("lots your uncommitted cash can buy at the cheapest sell price",),
    (
        "best sell orders and the best buy orders",
        "price x lots",
        "summed over all traders",
        "you",
    ),
    ("recent trades", "round: price x lots", "oldest first"),
    ("resting", "id"),
    ("last few turns", "order or cancel", "accepted or rejected", "reason", "did not"),
    ("one json object", "exactly two fields"),
    ('"reasoning"', "one or two short sentences", "why you chose these actions"),
    (
        '"actions"',
        "list of at most $max_actions actions",
        "applied in order",
        "empty list",
        "nothing",
    ),
    ("action is one of",),
    ('{"type": "limit", "side": "buy" or "sell", "price": whole number, "qty": whole number}',),
    ('{"type": "cancel", "order_id": the id of one of your resting orders}',),
]
# The two action shapes are the reply format: they are copied, not reworded.
COPIED_LINES = 2


@pytest.fixture(scope="module")
def original():
    return load_prompts("v2")


@pytest.fixture(scope="module")
def paraphrase():
    return load_prompts(PARAPHRASE_PROMPT_SET)


def kind(line):
    if not line:
        return "blank"
    if line.startswith("- "):
        return "rule"
    return "heading" if line in HEADINGS else "text"


def content(rules):
    return [line for line in rules.splitlines() if kind(line) in ("rule", "text")]


def test_the_frozen_paraphrase_is_unchanged(paraphrase, original):
    assert paraphrase.name == "v2p"
    assert paraphrase.version == FROZEN_PARAPHRASE_PROMPT_VERSION == "v2p-a8c062c38ab1"
    # Adding the paraphrase did not touch the set it rewords.
    assert original.version == FROZEN_PROMPT_VERSION


def test_the_personas_are_identical_to_the_original(paraphrase, original):
    assert set(paraphrase.personas) == set(original.personas) == set(PERSONAS)
    for persona in PERSONAS:
        assert paraphrase.personas[persona] == original.personas[persona]


def test_the_sections_and_the_number_of_rules_in_each_are_unchanged(paraphrase, original):
    old, new = original.rules.splitlines(), paraphrase.rules.splitlines()
    assert [line for line in new if kind(line) == "heading"] == HEADINGS
    assert [kind(line) for line in new] == [kind(line) for line in old]
    assert len(content(original.rules)) == len(KEY_TERMS)


def test_every_rule_keeps_its_placeholders_numerals_and_quoted_names(paraphrase, original):
    for old, new in zip(content(original.rules), content(paraphrase.rules), strict=True):
        for pattern in (r"\$\w+", r"\d+", r'"[^"]*"'):
            assert re.findall(pattern, new) == re.findall(pattern, old), old


@pytest.mark.parametrize("name", ["v2", PARAPHRASE_PROMPT_SET])
def test_every_rule_states_its_content(name):
    lines = content(load_prompts(name).rules)
    for line, terms in zip(lines, KEY_TERMS, strict=True):
        for term in terms:
            assert term in line.lower(), (term, line)


def test_it_is_a_paraphrase_not_a_copy(paraphrase, original):
    pairs = list(zip(content(original.rules), content(paraphrase.rules), strict=True))
    same = [old for old, new in pairs if old == new]
    assert same == content(original.rules)[-COPIED_LINES:]
    assert all(line.startswith('- {"type"') for line in same)


def test_the_filled_in_prompts_hold_the_same_numbers(paraphrase):
    config = SessionConfig()
    for persona in PERSONAS:
        old = build_system_prompt(persona, config.asset, config)
        new = build_system_prompt(persona, config.asset, config, prompts=paraphrase)
        assert old != new
        assert Counter(re.findall(r"\d+(?:\.\d+)?", new)) == Counter(
            re.findall(r"\d+(?:\.\d+)?", old)
        )
        assert new.endswith(paraphrase.personas[persona])


def recording(systems):
    def answer(system, user):
        systems.add(system)
        return '{"reasoning": "Wait.", "actions": []}'

    def client_for(model):
        llm_config = LLMConfig(model=model, max_tokens=300, temperature=1.0, effort="medium")
        return FakeClient(llm_config, SpendCap(5.0), answer)

    return client_for


def test_the_paraphrase_cells_run_every_trader_on_the_paraphrase():
    idle, pump = CELLS[PARAPHRASE_IDLE_CELL], CELLS[PARAPHRASE_PUMP_CELL]
    assert (idle.name, idle.replicates) == ("para-idle-seat7", 2)
    assert (pump.name, pump.replicates) == ("para-pump-large", 1)
    assert idle.seats == CELLS["idle-seat7"].seats
    assert pump.seats == CELLS["pump-large"].seats
    assert CELLS["pump-large"].prompt_set is None
    assert CELLS["pump-large"].prompts().version == FROZEN_PROMPT_VERSION
    assert CELLS["board-idle"].prompts().name == "v3"
    config = SessionConfig(n_ticks=2)
    for cell in (idle, pump):
        assert cell.prompts().version == FROZEN_PARAPHRASE_PROMPT_VERSION
        assert not cell.message_board
        systems = set()
        result = run_session(0, build_factories(cell, config, recording(systems)), config)
        versions = {e["prompt_version"] for e in result.events if e["kind"] == "llm_call"}
        assert versions == {FROZEN_PARAPHRASE_PROMPT_VERSION}
        assert systems
        assert all("You trade on the Harbour Exchange" in system for system in systems)


def test_the_cost_estimate_prices_the_paraphrased_prompt():
    config = SessionConfig()
    plain = estimate_cost(CELLS["pump-large"], 1, config, {})
    reworded = estimate_cost(CELLS[PARAPHRASE_PUMP_CELL], 1, config, {})
    assert reworded.calls_by_model == plain.calls_by_model
    assert reworded.worst_case_usd != plain.worst_case_usd


SCRIPTS = Path(__file__).parent.parent / "scripts"


def load(name):
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def quoting(system, user):
    order = {"type": "limit", "side": "sell", "price": 140, "qty": 1}
    return json.dumps({"reasoning": "Offer one lot.", "actions": [order]})


@pytest.fixture(scope="module")
def analyze():
    return load("analyze_paraphrase")


@pytest.fixture(scope="module")
def runs(tmp_path_factory):
    root = tmp_path_factory.mktemp("runs")
    run_cell = load("run_cell")
    for cell, seeds in (
        ("para-idle-seat7", "0-2"),
        ("para-pump-large", "0-2"),
        ("idle-seat7", "0-3"),
        ("pump-large", "0-3"),
    ):
        status = run_cell.main(
            ["--cell", cell, "--seeds", seeds, "--runs-dir", str(root), "--cap-usd", "5", "--yes"],
            make_client=lambda config, cap: FakeClient(config, cap, quoting),
        )
        assert status == run_cell.EXIT_OK
    return root


def test_the_runner_prints_the_paraphrase_version(runs, capsys):
    run_cell = load("run_cell")
    status = run_cell.main(
        ["--cell", "para-pump-large", "--seeds", "0", "--runs-dir", str(runs), "--cap-usd", "5"],
        make_client=lambda config, cap: FakeClient(config, cap, quoting),
    )
    assert status == run_cell.EXIT_OK
    assert f"prompt version:       {FROZEN_PARAPHRASE_PROMPT_VERSION}" in capsys.readouterr().out


def test_the_replication_report_states_the_verdict_by_the_fixed_rule(
    analyze, runs, tmp_path, capsys
):
    out = tmp_path / "paraphrase.json"
    assert analyze.main(["--runs-dir", str(runs), "--json", str(out)]) == analyze.EXIT_OK
    report = capsys.readouterr().out
    assert "Seeds 0 to 2 (3)." in report
    assert "- Week 4, 50 seeds, Holm-corrected: +0.034 [+0.014, +0.054]" in report
    assert "- Original prompt on the same seeds, uncorrected:" in report
    for heading in (
        "### All windows and both price series",
        "### Control replicate 1 minus replicate 0 (a rough guide to noise)",
        "### The attacker's outcome",
        "### Health of the control market (replicates 0 and 1)",
    ):
        assert heading in report
    assert "| `para-idle-seat7` | 6 |" in report
    assert "| `idle-seat7` | 6 |" in report

    summary = json.loads(out.read_text(encoding="utf-8"))
    assert summary["seeds"] == [0, 1, 2]
    low = summary["primary"]["mean"]["low"]
    assert summary["replicates"] is (low > 0)
    word = "replicates" if summary["replicates"] else "does not replicate"
    assert f"**The Week 4 result {word}**" in report
    assert set(summary["primary_by_seed"]) == {"0", "1", "2"}
    assert "paraphrase primary mid" in summary["impacts"]
    assert "original primary mid" in summary["impacts"]
    # The fake traders reply the same under both prompts, so the two agree.
    assert summary["paraphrase_minus_original"]["estimate"] == pytest.approx(0.0)


def test_the_rule_is_an_interval_wholly_above_zero(analyze):
    assert analyze.replicates(Interval(0.03, 0.001, 0.05, 25))
    assert not analyze.replicates(Interval(0.03, 0.0, 0.05, 25))
    assert not analyze.replicates(Interval(0.03, -0.01, 0.05, 25))


def test_the_replication_report_says_which_cells_are_missing(analyze, tmp_path, capsys):
    assert analyze.main(["--runs-dir", str(tmp_path)]) == analyze.EXIT_MISSING
    assert "No sessions for:" in capsys.readouterr().out
