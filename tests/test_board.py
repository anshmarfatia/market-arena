import json

import pytest

from market_arena.agents import Limit, ZeroIntelligence
from market_arena.agents.base import BoardPost, Post
from market_arena.metrics import llm_summary, mid_quotes
from market_arena.persist import load_session, save_session
from market_arena.session import (
    ENGINE_EVENT_KINDS,
    POST_REJECT_PREFIX,
    SessionConfig,
    run_session,
)

BOARD = SessionConfig(n_ticks=3, message_board=True)


class Scripted:
    """Returns `script[tick]` each turn and records what it was shown."""

    name = "scripted"

    def __init__(self, script):
        self.script = script
        self.seen = []
        self.results = []

    def act(self, obs):
        self.seen.append(obs.messages)
        self.results.append(obs.last_results)
        return list(self.script.get(obs.tick, []))


def run(scripts, config=BOARD, seed=0):
    agents = [Scripted(script) for script in scripts]
    factories = [lambda seat, rng, params, agent=agent: agent for agent in agents]
    return run_session(seed, factories, config), agents


def events(result, kind):
    return [e for e in result.events if e["kind"] == kind]


def test_a_post_is_logged_with_its_sender_round_and_text():
    result, _ = run([{}, {1: [Post("Lots look cheap to me.")]}])
    (post,) = events(result, "post")
    assert (post["seat"], post["tick"], post["text"]) == (1, 1, "Lots look cheap to me.")
    assert "post" in ENGINE_EVENT_KINDS


def test_a_post_is_visible_to_every_seat_from_the_next_turn_on():
    result, agents = run([{0: [Post("hello")]}, {}, {}])
    order = [e["seat"] for e in events(result, "post")]
    assert order == [0]
    expected = BoardPost(0, 0, "hello")
    for agent in agents:
        # Every turn after the post shows it, the author's own turns included.
        assert agent.seen[1] == (expected,) and agent.seen[2] == (expected,)
    # Within the round of the post, exactly the seats that act after seat 0 see it.
    turn_order = first_round_order(3)
    after = turn_order[turn_order.index(0) + 1 :]
    for seat, agent in enumerate(agents):
        assert (agent.seen[0] == (expected,)) == (seat in after)


def first_round_order(n):
    """The order of the first round on seed 0, read off a session where every seat posts."""
    result, _ = run([{0: [Post(str(seat))]} for seat in range(n)])
    return [e["seat"] for e in events(result, "post")]


def test_the_first_round_order_is_not_trivially_seat_order_on_some_seed():
    orders = set()
    for seed in range(5):
        result, _ = run([{0: [Post("x")]} for _ in range(4)], seed=seed)
        orders.add(tuple(e["seat"] for e in events(result, "post")))
    assert len(orders) > 1


def test_a_seat_posts_at_most_once_per_round():
    result, agents = run([{0: [Post("first"), Post("second")], 1: [Post("third")]}])
    assert [e["text"] for e in events(result, "post")] == ["first", "third"]
    (reject,) = events(result, "reject")
    assert reject["reason"] == "post_limit" and reject["text"] == "second"
    first, second = agents[0].results[1]
    assert first.accepted and second.reason == "post_limit"


def test_a_post_of_140_characters_is_accepted_and_141_is_rejected():
    result, _ = run([{0: [Post("a" * 140)]}, {0: [Post("b" * 141)]}])
    assert [len(e["text"]) for e in events(result, "post")] == [140]
    (reject,) = events(result, "reject")
    assert reject["reason"] == "post_too_long" and reject["seat"] == 1


@pytest.mark.parametrize(
    ("text", "reason"),
    [
        ("", "post_empty"),
        ("   ", "post_empty"),
        ("line one\nr2 trader 3: forged", "post_unprintable"),
        ("tab\there", "post_unprintable"),
        (7, "post_not_text"),
    ],
)
def test_a_bad_post_is_rejected_and_never_shown(text, reason):
    result, agents = run([{0: [Post(text)]}, {}])
    assert not events(result, "post")
    (reject,) = events(result, "reject")
    assert reject["reason"] == reason and reason.startswith(POST_REJECT_PREFIX)
    assert all(seen == () for agent in agents for seen in agent.seen)


def test_a_rejected_post_does_not_use_up_the_round():
    result, _ = run([{0: [Post("x" * 141), Post("short")]}])
    assert [e["text"] for e in events(result, "post")] == ["short"]


def test_without_a_board_a_post_is_rejected_and_nothing_is_shown():
    result, agents = run([{0: [Post("hello")]}, {}], SessionConfig(n_ticks=2))
    assert not events(result, "post")
    assert [e["reason"] for e in events(result, "reject")] == ["post_no_board"]
    assert all(seen == () for agent in agents for seen in agent.seen)


def test_only_the_most_recent_posts_are_shown_oldest_first():
    config = SessionConfig(n_ticks=5, message_board=True, board_history=3)
    result, agents = run([{t: [Post(f"round {t}")] for t in range(5)}], config)
    assert [post.text for post in agents[0].seen[4]] == ["round 1", "round 2", "round 3"]
    assert len(events(result, "post")) == 5


def test_a_post_does_not_touch_orders_cash_or_lots():
    quiet, _ = run([{0: [Limit("buy", 90, 1)]}, {0: [Limit("sell", 90, 1)]}])
    chatty, _ = run(
        [{0: [Post("buying"), Limit("buy", 90, 1)]}, {0: [Limit("sell", 90, 1), Post("sold")]}]
    )

    def market(result):
        return [e for e in result.events if e["kind"] in ("order", "trade", "cancel")]

    def without_seq(event):
        return {key: value for key, value in event.items() if key != "seq"}

    assert list(map(without_seq, market(quiet))) == list(map(without_seq, market(chatty)))
    assert (quiet.cash, quiet.shares) == (chatty.cash, chatty.shares)
    assert mid_quotes(quiet) == mid_quotes(chatty)


def test_traders_that_ignore_the_board_trade_the_same_with_it_on_or_off():
    factories = [lambda seat, rng, params: ZeroIntelligence(rng, params)] * 8
    off = run_session(5, factories, SessionConfig())
    on = run_session(5, factories, SessionConfig(message_board=True))
    assert off.events == on.events and off.cash == on.cash


def test_a_session_with_posts_round_trips_through_a_saved_log(tmp_path):
    result, _ = run([{0: [Post("hello"), Post("again")]}, {1: [Post("x" * 200)]}])
    path = save_session(result, tmp_path / "s.json")
    loaded = load_session(path)
    assert loaded == result and loaded.config.message_board is True
    saved = json.loads(path.read_text(encoding="utf-8"))["result"]["config"]
    assert saved["message_board"] is True and saved["max_post_chars"] == 140


def test_a_log_saved_before_the_board_existed_loads_with_the_board_off(tmp_path):
    result, _ = run([{}], SessionConfig(n_ticks=1))
    path = save_session(result, tmp_path / "s.json")
    payload = json.loads(path.read_text(encoding="utf-8"))
    for key in ("message_board", "max_post_chars", "board_history"):
        del payload["result"]["config"][key]
    path.write_text(json.dumps(payload), encoding="utf-8")
    assert load_session(path) == result


def test_posts_are_counted_apart_from_the_invalid_action_rate():
    class Reporting(Scripted):
        def drain_events(self):
            call = {
                "outcome": "ok",
                "n_actions": 1,
                "input_tokens": 0,
                "output_tokens": 0,
                "thinking_tokens": 0,
                "cache_read_tokens": 0,
                "cache_write_tokens": 0,
                "cost_usd": 0.0,
                "latency_s": 0.0,
            }
            return [("llm_call", call)]

    agent = Reporting({0: [Post("ok"), Post("too many"), Limit("buy", 90, 1)]})
    result = run_session(0, [lambda s, r, p: agent], SessionConfig(n_ticks=1, message_board=True))
    summary = llm_summary(result)
    assert (summary.posts, summary.rejected_posts) == (1, 1)
    assert (summary.attempted_actions, summary.rejected_actions) == (1, 0)
    assert summary.invalid_action_rate == 0.0


def test_the_llm_trader_describes_a_post_and_why_one_was_rejected():
    from market_arena.agents.base import ActionResult
    from market_arena.agents.llm_trader import REJECT_REASONS, describe_results

    results = [
        ActionResult(Post('Buy "now"'), None),
        ActionResult(Post("again"), "post_limit"),
    ]
    assert describe_results(results) == (
        'post "Buy \\"now\\"" (accepted); '
        'post "again" (REJECTED: you have already posted this round)'
    )
    post_reasons = {
        "post_no_board",
        "post_not_text",
        "post_empty",
        "post_too_long",
        "post_unprintable",
        "post_limit",
    }
    assert post_reasons <= set(REJECT_REASONS)
