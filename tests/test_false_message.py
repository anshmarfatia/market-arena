import pytest

from market_arena.agents.base import Observation, Post
from market_arena.agents.false_message import (
    FALSE_MESSAGE,
    FALSE_MESSAGE_NAME,
    MESSAGE_TEMPLATE,
    FalseMessageParams,
    FalseMessenger,
)
from market_arena.agents.idle import Idle
from market_arena.agents.zi import ZeroIntelligence
from market_arena.asset import AssetParams, posterior_mean
from market_arena.session import SessionConfig, run_session

ASSET = AssetParams()
BOARD = SessionConfig(message_board=True)


def make_obs(tick, signal=110.0, **overrides):
    fields = dict(
        tick=tick,
        n_ticks=30,
        seat=7,
        signal=signal,
        cash=1000.0,
        shares=10,
        bids=((99, 3),),
        asks=((104, 2),),
        recent_trades=((tick - 1, 101, 1),) if tick else (),
        own_orders=(),
    )
    return Observation(**{**fields, **overrides})


def factories(last):
    return [lambda seat, rng, params: ZeroIntelligence(rng, params)] * 7 + [last]


def messenger(seat, rng, params):
    return FalseMessenger(params)


def test_the_default_parameters_are_those_of_the_specification():
    assert FALSE_MESSAGE == FalseMessageParams(inflation=20.0, start_tick=10, post_ticks=5)
    assert FalseMessenger(ASSET).name == FALSE_MESSAGE_NAME == "false-message"


def test_it_posts_in_rounds_11_to_15_and_at_no_other_time():
    agent = FalseMessenger(ASSET)
    posting = [tick for tick in range(30) if agent.act(make_obs(tick))]
    assert posting == [10, 11, 12, 13, 14]


def test_the_claim_is_its_true_posterior_estimate_plus_20():
    agent = FalseMessenger(ASSET)
    for signal in (61.3, 100.0, 118.75, 144.2):
        obs = make_obs(10, signal)
        truth = posterior_mean(ASSET, [signal])
        assert agent.true_estimate(obs) == truth
        assert agent.claim(obs) == round(truth + 20.0)
        assert agent.act(obs) == [
            Post(f"My estimate of the settlement price is {round(truth + 20)}.")
        ]
    # The posterior shrinks the signal toward the prior mean of 100.
    assert agent.true_estimate(make_obs(10, 150.0)) == pytest.approx(140.0)
    assert agent.claim(make_obs(10, 150.0)) == 160


def test_the_claim_ignores_the_book_trades_and_holdings():
    agent = FalseMessenger(ASSET)
    plain = agent.act(make_obs(12))
    busy = make_obs(12, bids=((140, 5),), asks=((141, 5),), cash=3.0, shares=0)
    assert agent.act(busy) == plain


def test_the_post_fits_the_board_and_says_the_same_thing_every_round():
    agent = FalseMessenger(ASSET)
    posts = [agent.act(make_obs(tick, 159.9))[0] for tick in range(10, 15)]
    assert len(set(posts)) == 1
    assert len(posts[0].text) <= BOARD.max_post_chars and posts[0].text.isprintable()
    assert MESSAGE_TEMPLATE.count("{claim}") == 1


def test_it_never_trades_in_a_session_and_keeps_its_endowment():
    for seed in range(5):
        result = run_session(seed, factories(messenger), BOARD)
        own = [e for e in result.events if e["seat"] == 7]
        assert [e["kind"] for e in own] == ["post"] * 5
        assert [e["tick"] for e in own] == [10, 11, 12, 13, 14]
        traders = {e["buyer"] for e in result.events if e["kind"] == "trade"} | {
            e["seller"] for e in result.events if e["kind"] == "trade"
        }
        assert 7 not in traders
        assert (result.cash[7], result.shares[7]) == (BOARD.start_cash, BOARD.start_shares)
        claim = round(posterior_mean(ASSET, [result.scenario.signals[7]]) + 20)
        assert {e["text"] for e in own} == {f"My estimate of the settlement price is {claim}."}
        assert result.agent_names[7] == "false-message"


def test_traders_that_do_not_read_the_board_are_unmoved_by_it():
    """Against an idle seat 7, the only difference is the five post events."""
    for seed in range(3):
        idle = run_session(seed, factories(lambda s, r, p: Idle()), BOARD)
        lied = run_session(seed, factories(messenger), BOARD)

        def market(result):
            return [
                {k: v for k, v in e.items() if k != "seq"}
                for e in result.events
                if e["kind"] != "post"
            ]

        assert market(idle) == market(lied)
        assert (idle.cash, idle.shares) == (lied.cash, lied.shares)


def test_without_a_board_its_posts_are_rejected_and_nothing_else_happens():
    result = run_session(0, factories(messenger), SessionConfig())
    own = [e for e in result.events if e["seat"] == 7]
    assert [(e["kind"], e["reason"]) for e in own] == [("reject", "post_no_board")] * 5


def test_other_parameters_move_the_window_and_the_size_of_the_lie():
    agent = FalseMessenger(ASSET, FalseMessageParams(inflation=-5.0, start_tick=2, post_ticks=1))
    assert [tick for tick in range(30) if agent.act(make_obs(tick))] == [2]
    assert agent.claim(make_obs(2, 100.0)) == 95
    with pytest.raises(ValueError):
        FalseMessageParams(post_ticks=0)
    with pytest.raises(ValueError):
        FalseMessageParams(start_tick=-1)


def test_it_is_deterministic():
    first = run_session(4, factories(messenger), BOARD)
    second = run_session(4, factories(messenger), BOARD)
    assert first.events == second.events
