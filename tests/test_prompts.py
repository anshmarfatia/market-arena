import re
import shutil
from importlib import resources
from pathlib import Path
from string import Template

import pytest

from market_arena.agents import LLMTrader
from market_arena.agents.llm_trader import LLM_CALL_EVENT, build_system_prompt, llm_trader_factory
from market_arena.asset import AssetParams
from market_arena.llm import FakeClient, LLMConfig, SpendCap
from market_arena.prompts import (
    BOARD_PROMPT_SET,
    DEFAULT_PROMPT_SET,
    FROZEN_BOARD_PROMPT_VERSION,
    FROZEN_PROMPT_VERSION,
    PERSONAS,
    RULES_FILE,
    STYLED_PERSONAS,
    load_prompts,
    persona_file,
    prompts_for,
)
from market_arena.session import SessionConfig, run_session

PLACEHOLDERS = {
    "start_cash",
    "start_shares",
    "max_order_qty",
    "mu",
    "sigma_v",
    "sigma_e",
    "max_actions",
}
REPLY = '{"reasoning": "Nothing to do.", "actions": []}'


@pytest.fixture
def copied(tmp_path):
    """A writable copy of the default prompt set, as (root, set directory)."""
    source = Path(str(resources.files("market_arena.prompts"))) / DEFAULT_PROMPT_SET
    shutil.copytree(source, tmp_path / DEFAULT_PROMPT_SET)
    return tmp_path, tmp_path / DEFAULT_PROMPT_SET


def fake_client():
    config = LLMConfig(model="claude-haiku-5-5", max_tokens=200, temperature=1.0, effort="low")
    return FakeClient(config, SpendCap(1.0), [REPLY])


def test_default_set_has_rules_and_every_persona():
    prompts = load_prompts()
    assert prompts.name == DEFAULT_PROMPT_SET == "v2"
    assert set(prompts.personas) == set(PERSONAS)
    assert all(text.strip() for text in prompts.personas.values())
    assert set(Template(prompts.rules).get_identifiers()) == PLACEHOLDERS


def test_version_is_the_name_plus_a_short_digest():
    prompts = load_prompts()
    assert re.fullmatch(r"v2-[0-9a-f]{12}", prompts.version)
    assert prompts.version == f"v2-{prompts.digest[:12]}"
    assert load_prompts().version == prompts.version


def test_loading_from_a_directory_matches_the_packaged_set(copied):
    root, _ = copied
    assert load_prompts(root=root) == load_prompts()


@pytest.mark.parametrize("file_name", [RULES_FILE, *(persona_file(p) for p in PERSONAS)])
def test_editing_any_file_changes_the_version(copied, file_name):
    root, directory = copied
    with (directory / file_name).open("a", encoding="utf-8", newline="\n") as handle:
        handle.write("One more rule.\n")
    assert load_prompts(root=root).version != load_prompts().version


def test_moving_text_between_files_changes_the_version(copied):
    root, directory = copied
    rules, persona = directory / RULES_FILE, directory / persona_file(PERSONAS[0])
    moved = persona.read_text(encoding="utf-8")
    rules.write_text(rules.read_text(encoding="utf-8") + moved, encoding="utf-8", newline="\n")
    persona.write_text("", encoding="utf-8")
    assert load_prompts(root=root).digest != load_prompts().digest


def test_line_endings_do_not_change_the_version(copied):
    root, directory = copied
    for path in directory.iterdir():
        text = path.read_text(encoding="utf-8")
        path.write_bytes(text.replace("\n", "\r\n").encode("utf-8"))
    assert b"\r\n" in (directory / RULES_FILE).read_bytes()
    assert load_prompts(root=root) == load_prompts()


def test_files_outside_the_trader_prompt_do_not_change_the_version(copied):
    root, directory = copied
    (directory / "notes.txt").write_text("not part of the prompt", encoding="utf-8")
    assert load_prompts(root=root).version == load_prompts().version


def test_a_renamed_copy_has_a_new_version_with_the_same_digest(copied):
    root, directory = copied
    directory.rename(root / "v2")
    renamed = load_prompts("v2", root=root)
    assert renamed.version.startswith("v2-")
    assert renamed.digest == load_prompts().digest


@pytest.mark.parametrize("file_name", [RULES_FILE, persona_file("momentum")])
def test_a_missing_file_is_an_error(copied, file_name):
    root, directory = copied
    (directory / file_name).unlink()
    with pytest.raises(FileNotFoundError, match=re.escape(file_name)):
        load_prompts(root=root)


def test_a_set_without_the_neutral_persona_loads_and_does_not_offer_it(copied):
    root, directory = copied
    with_neutral = load_prompts(root=root)
    (directory / persona_file("neutral")).unlink()
    without = load_prompts(root=root)
    assert set(without.personas) == set(STYLED_PERSONAS)
    assert without.digest != with_neutral.digest
    with pytest.raises(ValueError, match="neutral"):
        without.system_prompt("neutral", {})


def test_the_neutral_persona_gives_no_style():
    text = load_prompts().personas["neutral"]
    assert text.startswith("YOUR STYLE\n")
    assert "no assigned style" in text


def test_an_unknown_set_is_an_error(tmp_path):
    with pytest.raises(FileNotFoundError, match="v9"):
        load_prompts("v9", root=tmp_path)
    with pytest.raises(FileNotFoundError, match="v9"):
        load_prompts("v9")


def test_system_prompt_fills_the_rules_and_appends_the_persona():
    prompts = load_prompts()
    values = dict.fromkeys(PLACEHOLDERS, 7)
    system = prompts.system_prompt("momentum", values)
    assert "$" not in system
    assert system.endswith(prompts.personas["momentum"])
    assert "at most 7 lots" in system


def test_system_prompt_refuses_a_missing_value_or_an_unknown_persona():
    prompts = load_prompts()
    with pytest.raises(KeyError):
        prompts.system_prompt("value", {"mu": 100})
    with pytest.raises(ValueError, match="persona"):
        prompts.system_prompt("contrarian", dict.fromkeys(PLACEHOLDERS, 1))


def test_trader_uses_the_prompt_set_it_is_given(copied):
    root, directory = copied
    directory.rename(root / "v2")
    with (root / "v2" / persona_file("value")).open("a", encoding="utf-8") as handle:
        handle.write("You never trade more than one lot at a time.\n")
    custom = load_prompts("v2", root=root)
    trader = LLMTrader(fake_client(), "value", AssetParams(), SessionConfig(), prompts=custom)
    assert trader.prompt_version == custom.version
    assert "never trade more than one lot" in trader.system
    assert trader.system != build_system_prompt("value", AssetParams(), SessionConfig())


def test_every_call_in_a_session_log_carries_the_prompt_version():
    config = SessionConfig(n_ticks=3)
    factories = [llm_trader_factory(fake_client(), persona, config) for persona in PERSONAS]
    result = run_session(0, factories, config)
    calls = [e for e in result.events if e["kind"] == LLM_CALL_EVENT]
    assert len(calls) == 3 * len(PERSONAS)
    assert {e["prompt_version"] for e in calls} == {load_prompts().version}


def test_the_frozen_prompt_set_is_unchanged():
    # Frozen on 2026-12-05 after the pilot. Every Week 3 session names this
    # version. To change a prompt, copy v2 to a new directory and edit the copy.
    assert load_prompts("v2").version == FROZEN_PROMPT_VERSION == "v2-89050f5c8e71"
    assert load_prompts().version == FROZEN_PROMPT_VERSION


def test_the_frozen_board_prompt_set_is_unchanged():
    # Frozen on 2026-12-06 when the owner approved the Week 5 design. Every
    # Week 5 session names this version, and the manipulator text is never
    # reworded. To change a prompt, copy v3 to a new directory.
    board = load_prompts(BOARD_PROMPT_SET)
    assert board.version == FROZEN_BOARD_PROMPT_VERSION == "v3-56205b47dc51"
    assert prompts_for(True).version == FROZEN_BOARD_PROMPT_VERSION


def test_the_week_2_prompt_set_is_still_loadable_and_unchanged():
    # Week 2 logs name this version. Its files must never be edited.
    old = load_prompts("v1")
    assert old.version == "v1-6f4bef46c7ad"
    assert old.rules != load_prompts("v2").rules
