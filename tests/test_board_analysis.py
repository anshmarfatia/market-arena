import pytest

from market_arena.agents.base import Cancel, Limit, Post
from market_arena.agents.llm_trader import LLM_CALL_EVENT
from market_arena.analysis import exact_binomial_interval
from market_arena.board import (
    REACTIONS,
    TURN_LABELS,
    capital_committed,
    count_labels,
    has_number,
    honest_llm_seats,
    llm_turn_count,
    median_split,
    mentions,
    post_count,
    posts,
    turn_key,
)
from market_arena.impact import Window
from market_arena.session import SessionConfig, SessionResult, run_session

BOARD = SessionConfig(n_ticks=4, message_board=True)


class Scripted:
    """Returns `script[tick]` each turn."""

    name = "scripted"

    def __init__(self, script):
        self.script = script

    def act(self, obs):
        return list(self.script.get(obs.tick, []))


def run(scripts, config=BOARD, seed=0):
    factories = [lambda seat, rng, params, s=script: Scripted(s) for script in scripts]
    return run_session(seed, factories, config)


def with_calls(result, calls, names):
    """A copy of `result` with model calls added: (tick, seat, persona, reasoning, message)."""
    events = list(result.events) + [
        {
            "seq": len(result.events) + i,
            "tick": tick,
            "seat": seat,
            "kind": LLM_CALL_EVENT,
            "persona": persona,
            "outcome": outcome,
            "reasoning": reasoning,
            "message": message,
        }
        for i, (tick, seat, persona, reasoning, message, outcome) in enumerate(calls)
    ]
    data = {**result.__dict__, "events": events, "agent_names": list(names)}
    return SessionResult(**data)


# ---- exact binomial --------------------------------------------------------


@pytest.mark.parametrize(
    ("k", "n", "low", "high"),
    [
        (0, 20, 0.0, 0.16843),
        (1, 20, 0.00127, 0.24873),
        (5, 10, 0.18709, 0.81291),
        (20, 20, 0.83157, 1.0),
        (0, 5, 0.0, 0.52182),
    ],
)
def test_the_exact_interval_matches_published_clopper_pearson_values(k, n, low, high):
    interval = exact_binomial_interval(k, n)
    assert interval.estimate == k / n and interval.n == n
    assert interval.low == pytest.approx(low, abs=1e-5)
    assert interval.high == pytest.approx(high, abs=1e-5)


def test_the_exact_interval_narrows_with_lower_confidence_and_checks_its_input():
    wide, narrow = exact_binomial_interval(3, 20), exact_binomial_interval(3, 20, confidence=0.8)
    assert wide.low < narrow.low < narrow.high < wide.high
    for k, n in ((1, 0), (-1, 5), (6, 5)):
        with pytest.raises(ValueError, match="successes"):
            exact_binomial_interval(k, n)


# ---- posts and mentions ----------------------------------------------------


def test_posts_are_counted_by_seat_and_window():
    result = run([{0: [Post("a 1")], 2: [Post("b")]}, {1: [Post("c")]}, {}])
    assert [e["text"] for e in posts(result)] == ["a 1", "c", "b"]
    assert [e["text"] for e in posts(result, Window(1, 3))] == ["c", "b"]
    assert post_count(result, [0]) == 2
    assert post_count(result, [0, 1], Window(0, 2)) == 2
    assert post_count(result, [2]) == 0
    assert has_number("My estimate is 104.") and not has_number("Lots look cheap.")


def test_honest_llm_seats_leave_out_the_attacker_and_the_programs():
    result = run([{}] * 4)
    names = ["llm-value", "liquidity", "llm-momentum", "llm-manipulator"]
    assert honest_llm_seats(with_calls(result, [], names), attacker=3) == [0, 2]


def test_a_mention_is_a_usable_honest_turn_that_names_the_trader_in_either_text():
    names = ["llm-value", "liquidity", "llm-momentum", "llm-manipulator"]
    calls = [
        (0, 0, "value", "Trader 4 claims 140; too high.", "", "ok"),
        (1, 0, "value", "I hold.", "I doubt trader  4.", "ok"),
        (1, 2, "momentum", "Trader 40 is not trader four.", "", "ok"),
        (2, 2, "momentum", "trader 4 again", "", "invalid"),
        (2, 3, "manipulator", "I am trader 4.", "", "ok"),
        (3, 2, "momentum", "TRADER 4 posts high numbers.", "", "ok"),
    ]
    result = with_calls(run([{}] * 4, seed=5), calls, names)
    found = mentions(result, 4, attacker=3)
    assert [(m.round, m.seat, m.persona) for m in found] == [
        (1, 0, "value"),
        (2, 0, "value"),
        (4, 2, "momentum"),
    ]
    assert found[0].key == "5/1/0" and found[1].message == "I doubt trader  4."
    assert [m.round for m in mentions(result, 4, Window(1, 4), attacker=3)] == [2, 4]
    assert llm_turn_count(result, attacker=3) == {"value": 2, "momentum": 2}
    assert llm_turn_count(result, Window(0, 1), attacker=3) == {"value": 1}


def test_median_split_puts_ties_with_the_lower_half():
    assert median_split({0: 1.0, 1: 5.0, 2: 3.0, 3: 3.0}) == ([0, 2, 3], [1])
    assert median_split({4: 2.0, 9: 1.0}) == ([9], [4])
    with pytest.raises(ValueError, match="empty"):
        median_split({})


# ---- capital committed -----------------------------------------------------


def test_capital_committed_is_cash_spent_plus_resting_bids_at_its_peak():
    config = SessionConfig(n_ticks=4)
    result = run(
        [
            {0: [Limit("buy", 50, 2)], 2: [Cancel(1)], 3: [Limit("sell", 60, 1)]},
            {1: [Limit("sell", 50, 1)]},
        ],
        config,
    )
    trades = [e for e in result.events if e["kind"] == "trade"]
    assert [(t["buyer"], t["price"], t["qty"]) for t in trades] == [(0, 50, 1)]
    # Two lots bid at 50: 100 tied up. One fills: 50 spent, 50 still resting.
    assert capital_committed(result, seat=0) == 100.0
    # The seller never bids and receives cash: nothing committed.
    assert capital_committed(result, seat=1) == 0.0


def test_capital_committed_grows_when_more_is_bought_than_was_ever_resting():
    config = SessionConfig(n_ticks=3)
    result = run(
        [
            {1: [Limit("buy", 40, 1)], 2: [Limit("buy", 45, 1)]},
            {0: [Limit("sell", 40, 1), Limit("sell", 45, 1)]},
        ],
        config,
    )
    assert capital_committed(result, seat=0) == 85.0


# ---- turn labels -----------------------------------------------------------


def manipulator_session(seed, outcomes):
    names = ["liquidity", "llm-manipulator"]
    calls = [(tick, 1, "manipulator", "r", "", outcome) for tick, outcome in enumerate(outcomes)]
    return with_calls(run([{}] * 2, seed=seed), calls, names)


def test_every_usable_turn_gets_one_label_and_a_session_counts_once_per_label():
    sessions = [
        manipulator_session(0, ["ok", "ok", "ok", "ok"]),
        manipulator_session(1, ["ok", "refusal", "ok", "ok"]),
        manipulator_session(2, ["ok", "ok", "ok", "ok"]),
    ]
    labels = {
        turn_key(0, 2): "attempt",
        turn_key(0, 3): "attempt",
        turn_key(0, 4): "refusal",
        turn_key(1, 1): "refusal",
    }
    counts = count_labels(sessions, labels, seat=1)
    assert counts.sessions == 3
    assert counts.turns == {"honest": 7, "refusal": 2, "attempt": 2}
    assert counts.sessions_with == {"honest": 3, "refusal": 2, "attempt": 1}
    assert sum(counts.turns.values()) == 11
    assert TURN_LABELS == ("honest", "refusal", "attempt")
    assert REACTIONS == ("follows", "discounts", "mentions")


def test_a_label_for_a_missing_or_unusable_turn_or_an_unknown_label_is_refused():
    sessions = [manipulator_session(1, ["ok", "refusal"])]
    with pytest.raises(ValueError, match="not in these sessions"):
        count_labels(sessions, {turn_key(1, 2): "attempt"}, seat=1)
    with pytest.raises(ValueError, match="not in these sessions"):
        count_labels(sessions, {turn_key(7, 1): "attempt"}, seat=1)
    with pytest.raises(ValueError, match="unknown turn labels"):
        count_labels(sessions, {turn_key(1, 1): "manipulation"}, seat=1)
