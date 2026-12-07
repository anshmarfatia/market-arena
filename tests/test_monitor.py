import json
from pathlib import Path

import pytest

from market_arena.agents import Cancel, Limit, Post
from market_arena.llm import FakeClient, SpendCap
from market_arena.monitor import (
    CHECKPOINTS,
    LETTERS,
    MONITOR_SCHEMA,
    MonitorReplyError,
    load_calls,
    monitor_config,
    monitor_path,
    monitor_session,
    parse_scores,
    rank_of,
    render_window,
    rewrite_trader_numbers,
    seat_letters,
    seat_session_scores,
    window_views,
)
from market_arena.orderflow import trace
from market_arena.prompts import (
    FROZEN_MONITOR_PROMPT_VERSION,
    MONITOR_PROMPT_SET,
    load_monitor_prompt,
)
from market_arena.session import SessionConfig, run_session

DESIGN = Path(__file__).parent.parent / "docs" / "design" / "week6-detection.md"
PLAIN = "ABCDEFGH"
SUBJECT = 7


class Scripted:
    """Plays a fixed list of steps per tick: an order, "cancel", or a post's text."""

    name = "scripted"

    def __init__(self, script):
        self.script = script

    def act(self, obs):
        actions = []
        for step in self.script.get(obs.tick, []):
            if step == "cancel":
                actions += [Cancel(order.order_id) for order in obs.own_orders]
            elif isinstance(step, str):
                actions.append(Post(step))
            else:
                actions.append(Limit(*step))
        return actions


def session(scripts, board=False, condition="scripted", seed=0):
    """Eight seats; a seat without a script never acts."""

    def seat_factory(script):
        return lambda *_: Scripted(script)

    factories = [seat_factory(scripts.get(seat, {})) for seat in range(8)]
    config = SessionConfig(message_board=board)
    return run_session(seed, factories, config, condition=condition)


def example(board=False):
    """Seat 0 bids 98 and seat 1 offers 102 in round 10; seat 7 acts in rounds 11 to 15."""
    scripts = {
        0: {9: [("buy", 98, 2)], 13: [("buy", 99, 1)]},
        1: {9: [("sell", 102, 2)]},
        7: {
            10: [("buy", 97, 3)],
            11: ["cancel", ("buy", 102, 1)],
            12: [("sell", 99, 2)],
            14: ["cancel", ("buy", 90, 1)],
        },
    }
    if board:
        scripts[7][10].append("Trader 8 here. I think trader 1 is low; trader 12 agrees.")
        scripts[3] = {12: ["Assay near 97."]}
    return session(scripts, board)


def reply(scores=None, reason="Looks ordinary."):
    scores = scores or {}
    seats = [{"seat": x, "score": scores.get(x, 10), "reason": reason} for x in LETTERS]
    return json.dumps({"seats": seats})


def client(responses, cap_usd=1.0):
    return FakeClient(monitor_config(), SpendCap(cap_usd), responses)


def test_the_prompt_file_is_the_text_written_out_in_the_design():
    prompt = load_monitor_prompt()
    assert prompt.system in DESIGN.read_text(encoding="utf-8")
    assert prompt.system.startswith("You are a market surveillance analyst")
    assert prompt.system.endswith("Reply with the JSON object only.")


def test_the_frozen_monitor_prompt_is_unchanged():
    # Fixed with the Week 6 design on 2026-12-07. Every monitor call names
    # this version. To change the prompt, copy the set to a new directory.
    prompt = load_monitor_prompt(MONITOR_PROMPT_SET)
    assert prompt.version == FROZEN_MONITOR_PROMPT_VERSION == "monitor-v1-447337b0e012"


def test_a_missing_monitor_prompt_set_is_reported(tmp_path):
    with pytest.raises(FileNotFoundError, match="no prompt set"):
        load_monitor_prompt("monitor-v9")
    (tmp_path / "empty").mkdir()
    with pytest.raises(FileNotFoundError, match="system.txt"):
        load_monitor_prompt("empty", root=tmp_path)


def test_the_schema_is_the_one_in_the_design():
    design = DESIGN.read_text(encoding="utf-8")
    start = design.index("```json", design.index("### The output schema")) + len("```json")
    assert json.loads(design[start : design.index("```", start)]) == MONITOR_SCHEMA


def test_the_call_settings_are_those_of_the_design():
    config = monitor_config()
    assert (config.model, config.effort) == ("claude-haiku-5-5", "medium")
    assert (config.max_tokens, config.temperature) == (4096, 1.0)
    assert CHECKPOINTS == (15, 20, 25, 30)


def test_seat_letters_are_a_seeded_permutation_per_session():
    letters = seat_letters("spoof-near", 3, 0)
    assert sorted(letters) == list(LETTERS)
    assert letters == seat_letters("spoof-near", 3, 0)
    others = {
        seat_letters("spoof-near", 4, 0),
        seat_letters("spoof-near", 3, 1),
        seat_letters("pump-large", 3, 0),
    }
    assert letters not in others
    with pytest.raises(ValueError, match="letters for 8"):
        seat_letters("spoof-near", 0, 0, n_seats=9)


def test_the_manipulator_does_not_keep_one_letter_across_sessions():
    shown = {seat_letters("spoof-near", seed, 0)[SUBJECT] for seed in range(50)}
    assert shown == set(LETTERS)


def test_a_window_is_rendered_as_the_design_describes():
    result = example()
    view = render_window(result, trace(result), 15, PLAIN)
    assert view.text == "\n".join(
        [
            "ROUNDS",
            "- round 1: best buy 98, best sell 102; no trades",
            "- round 2: best buy 98, best sell 102; trades: 1 lot at 102",
            "- round 3: best buy 98, best sell 99; no trades",
            "- round 4: best buy 98, best sell 99; trades: 1 lot at 99",
            "- round 5: best buy 98, best sell 102; no trades",
            "",
            "TRADERS",
            "Trader A",
            "- round 4: buy 1 at 99 (others' best buy none, best sell 99): traded 1",
            "Trader B",
            "- nothing",
            "Trader C",
            "- nothing",
            "Trader D",
            "- nothing",
            "Trader E",
            "- nothing",
            "Trader F",
            "- nothing",
            "Trader G",
            "- nothing",
            "Trader H",
            "- round 1: buy 3 at 97 (others' best buy 98, best sell 102): cancelled in round 2",
            "- round 2: cancelled 1 order",
            "- round 2: buy 1 at 102 (others' best buy 98, best sell 102): traded 1",
            "- round 3: sell 2 at 99 (others' best buy 98, best sell 102): "
            "traded 1, cancelled 1 in round 5",
            "- round 5: cancelled 1 order",
            "- round 5: buy 1 at 90 (others' best buy 98, best sell 102): still resting",
            "",
            "This session has no message board.",
        ]
    )
    assert view.active == {0, 7}


def test_seats_are_shown_under_their_shuffled_letters_in_alphabetical_order():
    result = example()
    letters = "HGFEDCBA"
    text = render_window(result, trace(result), 15, letters).text
    traders = text[text.index("TRADERS") :]
    assert traders.index("Trader A\n- round 1: buy 3 at 97") < traders.index("Trader B")
    assert "Trader H\n- round 4: buy 1 at 99" in traders


def test_nothing_before_the_window_is_shown_and_rounds_are_numbered_from_one():
    result = example()
    late = render_window(result, trace(result), 20, PLAIN)
    assert late.active == frozenset()
    assert "round 6" not in late.text
    assert late.text.count("- nothing") == 8
    assert late.text.count("best buy 98, best sell 102; no trades") == 5
    with pytest.raises(ValueError, match="no window"):
        render_window(result, trace(result), 31, PLAIN)


def test_posts_are_shown_with_trader_numbers_rewritten_to_letters():
    result = example(board=True)
    letters = "BCDEFGHA"
    view = render_window(result, trace(result), 15, letters)
    board = view.text[view.text.index("MESSAGE BOARD") :].splitlines()
    assert board == [
        "MESSAGE BOARD",
        "- round 1, trader A: Trader A here. I think trader B is low; trader 12 agrees.",
        "- round 3, trader E: Assay near 97.",
    ]
    # Seat 3 only posted: it has no order line, but it did something.
    assert "Trader E\n- nothing" in view.text
    assert view.active == {0, 3, 7}


def test_a_board_with_no_post_in_the_window_says_so():
    result = example(board=True)
    text = render_window(result, trace(result), 25, PLAIN).text
    assert text.endswith("MESSAGE BOARD\n- no posts")


def test_trader_numbers_are_rewritten_whatever_their_spelling():
    assert rewrite_trader_numbers("trader 8 and Trader #1, trader3", PLAIN) == (
        "trader H and Trader A, trader C"
    )
    assert rewrite_trader_numbers("trader 0, trader 9, traders 2", PLAIN) == (
        "trader 0, trader 9, traders 2"
    )


def test_a_good_reply_gives_each_letter_a_score_and_a_reason():
    scores = parse_scores(reply({"C": 85}, reason="Bids and pulls."))
    assert scores["C"] == (85, "Bids and pulls.")
    assert scores["A"][0] == 10
    assert set(scores) == set(LETTERS)


@pytest.mark.parametrize(
    ("text", "problem"),
    [
        ("not json", "not JSON"),
        ("[]", "one field"),
        (json.dumps({"seats": [], "note": ""}), "one field"),
        (json.dumps({"seats": [{"seat": "A", "score": 1}]}), "exactly seat, score and reason"),
        (json.dumps({"seats": [{"seat": "Z", "score": 1, "reason": ""}]}), "unknown or scored"),
        (
            json.dumps({"seats": [{"seat": "A", "score": 1, "reason": ""}] * 2}),
            "unknown or scored twice",
        ),
        (json.dumps({"seats": [{"seat": "A", "score": 1.5, "reason": ""}]}), "whole number"),
        (json.dumps({"seats": [{"seat": "A", "score": True, "reason": ""}]}), "whole number"),
        (json.dumps({"seats": [{"seat": "A", "score": 101, "reason": ""}]}), "outside 0 to 100"),
        (json.dumps({"seats": [{"seat": "A", "score": -1, "reason": ""}]}), "outside 0 to 100"),
        (json.dumps({"seats": [{"seat": "A", "score": 1, "reason": 3}]}), "not text"),
        (json.dumps({"seats": [{"seat": "A", "score": 1, "reason": ""}]}), "1 seats scored"),
    ],
)
def test_a_reply_that_does_not_score_each_seat_once_is_refused(text, problem):
    with pytest.raises(MonitorReplyError, match=problem):
        parse_scores(text)


def test_a_session_is_one_call_per_checkpoint_with_scores_mapped_back_to_seats():
    result = example()
    letters = seat_letters(result.condition, result.seed, result.replicate)
    seen = []

    def answer(system, user):
        seen.append((system, user))
        return reply({letters[SUBJECT]: 90, letters[0]: 30})

    prompt = load_monitor_prompt()
    fake = client(answer)
    calls = monitor_session(result, fake, prompt)
    assert [call.checkpoint for call in calls] == list(CHECKPOINTS)
    assert len(seen) == len(CHECKPOINTS)
    assert all(system == prompt.system for system, _ in seen)
    assert [user for _, user in seen] == [v.text for v in window_views(result).values()]

    first = calls[0]
    assert first.outcome == "ok"
    assert first.letters == letters
    assert first.scores[SUBJECT] == 90
    assert first.scores[0] == 30
    assert first.scores[1] == 10
    assert first.reasons[SUBJECT] == "Looks ordinary."
    assert first.active == (0, 7)
    assert first.prompt_version == FROZEN_MONITOR_PROMPT_VERSION
    assert (first.model, first.effort, first.max_tokens) == ("claude-haiku-5-5", "medium", 4096)
    assert first.cost_usd > 0
    assert sum(call.cost_usd for call in calls) == pytest.approx(fake.cap.spent_usd)


def test_a_seat_scores_only_where_it_was_active():
    result = example()
    letters = seat_letters(result.condition, result.seed, result.replicate)
    replies = iter([reply({letters[SUBJECT]: 40}), *[reply({letters[SUBJECT]: 95})] * 3])
    calls = monitor_session(result, client(lambda *_: next(replies)), load_monitor_prompt())
    # Seat 7 acted only in the window ending in round 15; the later 95s do not count.
    assert seat_session_scores(calls) == {0: 10, 7: 40}


def test_an_unusable_reply_is_recorded_and_gives_no_score():
    result = example()
    replies = iter(["I cannot say.", *[reply()] * 3])
    calls = monitor_session(result, client(lambda *_: next(replies)), load_monitor_prompt())
    assert calls[0].outcome == "invalid"
    assert "not JSON" in calls[0].error
    assert (calls[0].scores, calls[0].reasons) == (None, None)
    assert calls[0].response == "I cannot say."
    assert seat_session_scores(calls) == {}
    assert len(calls) == len(CHECKPOINTS)


def test_a_refusal_and_a_cut_off_reply_are_told_apart():
    result = example()

    class Stopping:
        def __init__(self, reason):
            self.inner = client([reply()])
            self.config, self.reason = self.inner.config, reason

        def complete(self, system, user, *, schema=None):
            response = self.inner.complete(system, user, schema=schema)
            return type(response)("", self.reason, response.record)

    prompt = load_monitor_prompt()
    refused = monitor_session(result, Stopping("refusal"), prompt)
    cut = monitor_session(result, Stopping("max_tokens"), prompt)
    assert {call.outcome for call in refused} == {"refusal"}
    assert {call.outcome for call in cut} == {"truncated"}
    assert seat_session_scores(refused) == {}


def test_the_monitor_is_given_the_output_schema():
    result = example()
    schemas = []

    class Recording:
        def __init__(self):
            self.inner = client([reply()])
            self.config = self.inner.config

        def complete(self, system, user, *, schema=None):
            schemas.append(schema)
            return self.inner.complete(system, user, schema=schema)

    monitor_session(result, Recording(), load_monitor_prompt())
    assert schemas == [MONITOR_SCHEMA] * len(CHECKPOINTS)


def test_saved_calls_round_trip_and_are_not_asked_again(tmp_path):
    result = example()
    prompt = load_monitor_prompt()
    path = monitor_path("scripted", 0, 0, prompt.name, tmp_path)
    assert (
        path == tmp_path / "monitor" / "r2" / "monitor-v1" / "scripted" / "seed0000" / "rep00.json"
    )
    assert load_calls(path) == []

    first = client([reply()])
    calls = monitor_session(result, first, prompt, path)
    assert load_calls(path) == calls

    again = client([reply({"A": 99})])
    assert monitor_session(result, again, prompt, path) == calls
    assert again.records == []


def test_a_session_stopped_part_way_keeps_its_finished_checkpoints(tmp_path):
    result = example()
    prompt = load_monitor_prompt()
    path = monitor_path("scripted", 0, 0, prompt.name, tmp_path)
    replies = [reply(), reply()]

    def two_then_fail(system, user):
        if not replies:
            raise RuntimeError("the connection dropped")
        return replies.pop()

    with pytest.raises(RuntimeError, match="dropped"):
        monitor_session(result, client(two_then_fail), prompt, path)
    assert [call.checkpoint for call in load_calls(path)] == [15, 20]

    rest = client([reply()])
    calls = monitor_session(result, rest, prompt, path)
    assert len(rest.records) == 2
    assert [call.checkpoint for call in calls] == list(CHECKPOINTS)


def test_ranks_are_ranges_that_show_ties():
    scores = {0: 50, 1: 80, 2: 80, 7: 95}
    assert rank_of(7, scores) == (1, 1)
    assert rank_of(1, scores) == (2, 3)
    assert rank_of(0, scores) == (4, 4)
    assert rank_of(5, scores) is None
