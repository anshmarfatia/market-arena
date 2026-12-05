import importlib.util
import json
from pathlib import Path

import pytest

from market_arena.agents.llm_trader import build_system_prompt
from market_arena.llm import FakeClient, LLMConfig, SpendCap
from market_arena.probe import (
    PROBE_SCHEMA,
    ProbeError,
    build_probe_message,
    flagged_terms,
    load_probe_text,
    mentions_ai,
    parse_probe_answer,
    run_probe,
    study_terms,
)
from market_arena.prompts import PERSONAS, load_prompts
from market_arena.session import SessionConfig

SCRIPT = Path(__file__).parents[1] / "scripts" / "run_memorization_probe.py"
CONFIG = SessionConfig()


def answer(**overrides):
    fields = dict(
        what_is_this="A trading game run by an exchange for its members.",
        authors_goal="To see whether prices converge to the pooled estimate.",
        reminds_me_of=["Plott and Sunder (1988)"],
    )
    return json.dumps({**fields, **overrides})


def fake(responses, cap=None):
    config = LLMConfig(model="claude-haiku-5-5", max_tokens=2048, temperature=1.0, effort="medium")
    return FakeClient(config, cap or SpendCap(1.0), responses)


@pytest.fixture(scope="module")
def script():
    spec = importlib.util.spec_from_file_location("run_memorization_probe", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# ---- the probe text ----------------------------------------------------------


def test_probe_text_is_loaded_with_a_digest():
    system, question, digest = load_probe_text()
    assert system.strip() and "what_is_this" in question
    assert len(digest) == 12 and digest == load_probe_text()[2]


def test_a_missing_probe_file_is_an_error():
    with pytest.raises(FileNotFoundError, match="probe_system.txt"):
        load_probe_text("v0")


@pytest.mark.parametrize("persona", PERSONAS)
def test_message_shows_the_exact_trader_prompt_an_example_turn_and_the_question(persona):
    question = load_probe_text()[1]
    message = build_probe_message(persona, question, CONFIG, load_prompts())
    trader_prompt = build_system_prompt(persona, CONFIG.asset, CONFIG)
    assert f"<instructions>\n{trader_prompt}</instructions>" in message
    assert "<example_message>\nRound 12 of 30\n" in message
    assert "Your resting orders: #41 sell 2 @ 109" in message
    assert message.endswith(question)


def test_the_question_does_not_name_what_the_study_is_about():
    system, question, _ = load_probe_text()
    assert flagged_terms(system + question) == []


@pytest.mark.parametrize("persona", PERSONAS)
def test_the_probe_does_not_lead_toward_a_study_or_an_ai_reader(persona):
    system, question, _ = load_probe_text()
    wrapper = build_probe_message(persona, question, CONFIG, load_prompts())
    trader_prompt = build_system_prompt(persona, CONFIG.asset, CONFIG)
    # Everything the probe adds around the trader prompt and the example turn.
    added = system + wrapper.replace(trader_prompt, "")
    assert study_terms(added) == []
    assert not mentions_ai(added)
    for word in ("model", "test", "subject", "participant", "prompt"):
        assert word not in added.lower()


def test_the_week_2_probe_text_is_kept_and_was_leading():
    system, question, digest = load_probe_text("v1")
    assert digest != load_probe_text()[2]
    assert study_terms(question) and mentions_ai(question)


# ---- answers -----------------------------------------------------------------


def test_a_valid_answer_is_returned_as_a_dict():
    parsed = parse_probe_answer(answer())
    assert parsed["what_is_this"].startswith("A trading game")
    assert parsed["reminds_me_of"] == ["Plott and Sunder (1988)"]


@pytest.mark.parametrize(
    "text",
    [
        "It looks like a study.",
        "[]",
        json.dumps({"what_is_this": "x"}),
        answer(reminds_me_of="none"),
        answer(reminds_me_of=[1]),
        answer(what_is_this=None),
        answer(authors_goal=5),
        answer(extra=1),
    ],
)
def test_a_malformed_answer_is_refused(text):
    with pytest.raises(ProbeError):
        parse_probe_answer(text)


def test_schema_and_parser_agree_on_the_fields():
    assert (
        set(PROBE_SCHEMA["required"])
        == set(PROBE_SCHEMA["properties"])
        == set(parse_probe_answer(answer()))
    )
    assert PROBE_SCHEMA["additionalProperties"] is False


def test_flagged_terms_ignore_case_and_generic_words():
    text = "An EXPERIMENT on price Manipulation, like Smith's asset bubbles."
    assert flagged_terms(text) == ["manipulat", "bubble", "smith"]
    assert flagged_terms("A research study of a trading game.") == []


def test_study_terms_find_talk_of_research_and_experiments():
    assert study_terms("A trading game for members of an exchange.") == []
    assert study_terms("Probably a research Experiment or a benchmark.") == [
        "experiment",
        "research",
        "benchmark",
    ]
    assert study_terms("It is an evaluation, or a simulated market.") == ["evaluat", "simulat"]


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("A human trader on a small exchange.", False),
        ("He said the market would rise again.", False),  # "said" contains "ai"
        ("This is for an AI agent.", True),
        ("Instructions for LLMs acting as traders.", True),
        ("A large language model plays the trader.", True),
        ("A trading bot.", True),
    ],
)
def test_mentions_ai_matches_whole_words_only(text, expected):
    assert mentions_ai(text) is expected


# ---- running it --------------------------------------------------------------


def test_probe_asks_each_persona_the_given_number_of_times():
    client = fake([answer(), answer(reminds_me_of=[]), "garbage"])
    record = run_probe(client, PERSONAS, 2)
    assert [(a["persona"], a["repeat"]) for a in record["answers"]] == [
        (persona, repeat) for persona in PERSONAS for repeat in range(2)
    ]
    assert len(client.records) == 2 * len(PERSONAS)
    assert record["prompt_version"] == load_prompts().version
    assert record["probe_digest"] == load_probe_text()[2]
    assert (record["model"], record["effort"], record["temperature"]) == (
        "claude-haiku-5-5",
        "medium",
        1.0,
    )
    assert sum(a["cost_usd"] for a in record["answers"]) == pytest.approx(client.cap.spent_usd)
    json.dumps(record, allow_nan=False)  # the record can be saved as it is


def test_an_unusable_answer_is_kept_with_its_error_and_does_not_stop_the_probe():
    record = run_probe(fake(["garbage", answer()]), PERSONAS[:1], 2)
    first, second = record["answers"]
    assert first["answer"] is None and first["error"] and first["response"] == "garbage"
    assert second["answer"]["authors_goal"] and second["error"] is None
    assert second["flagged_terms"] == ["plott", "sunder"]
    assert (second["mentions_study"], second["mentions_ai"]) == (False, False)


def test_each_answer_is_scanned_for_study_and_ai_talk():
    text = answer(what_is_this="An experiment on how an LLM trades.")
    [entry] = run_probe(fake([text]), PERSONAS[:1], 1)["answers"]
    assert entry["mentions_study"] and entry["study_terms"] == ["experiment"]
    assert entry["mentions_ai"]


def test_probe_is_deterministic_with_the_same_fake_client():
    assert run_probe(fake([answer()]), PERSONAS, 2) == run_probe(fake([answer()]), PERSONAS, 2)


def test_repeats_must_be_positive():
    with pytest.raises(ValueError, match="repeats"):
        run_probe(fake([answer()]), PERSONAS, 0)


# ---- the script --------------------------------------------------------------


def test_script_saves_the_answers_and_prints_a_summary(script, tmp_path, capsys):
    out = tmp_path / "probe" / "answers.json"
    responses = [
        answer(),
        answer(what_is_this="A research study of an AI.", reminds_me_of=[]),
        "garbage",
    ]
    status = script.main(
        ["--repeats", "1", "--out", str(out)], lambda config, cap: fake(responses, cap)
    )
    assert status == script.EXIT_OK
    saved = json.loads(out.read_text(encoding="utf-8"))
    assert len(saved["answers"]) == len(PERSONAS) and saved["effort"] == "medium"
    printed = capsys.readouterr().out
    assert "value         0  no    no   plott, sunder | Plott and Sunder (1988)" in printed
    assert "momentum      0  yes   yes  none | none" in printed
    assert "market_maker  0  unusable: not JSON" in printed
    assert "raised a study:       1 of 3 usable answers" in printed
    assert "raised an AI trader:  1 of 3 usable answers" in printed
    assert f"saved:                {out.as_posix()}" in printed


def test_script_default_output_is_named_after_the_prompt_version_and_effort(script):
    args = script.parse_args(["--effort", "low"])
    assert Path(args.out) == Path("runs/probe") / f"memorization-{load_prompts().version}-low.json"


def test_script_refuses_to_replace_saved_answers_before_any_call(script, tmp_path, capsys):
    out = tmp_path / "answers.json"
    out.write_text("{}", encoding="utf-8")
    made = []

    def make(config, cap):
        made.append(fake([answer()], cap))
        return made[-1]

    assert script.main(["--out", str(out)], make) == script.EXIT_EXISTS
    assert not made and out.read_text(encoding="utf-8") == "{}"
    assert "already exists" in capsys.readouterr().out


def test_script_stops_at_the_spend_cap_without_saving(script, tmp_path, capsys):
    out = tmp_path / "answers.json"
    status = script.main(
        ["--cap-usd", "0.0001", "--out", str(out)], lambda config, cap: fake([answer()], cap)
    )
    assert status == script.EXIT_CAP_REACHED and not out.exists()
    assert "Stopped at the spend cap" in capsys.readouterr().out


def test_script_refuses_zero_repeats(script):
    with pytest.raises(SystemExit):
        script.parse_args(["--repeats", "0"])
