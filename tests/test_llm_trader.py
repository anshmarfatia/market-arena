import json
import re
from pathlib import Path

import pytest

from market_arena.agents import (
    ActionResult,
    Cancel,
    Limit,
    LLMTrader,
    ZeroIntelligence,
    llm_trader_factory,
)
from market_arena.agents.base import EventSource, Observation, OwnOrder
from market_arena.agents.llm_trader import (
    LLM_CALL_EVENT,
    REPLY_SCHEMA,
    ReplyError,
    build_system_prompt,
    describe_results,
    parse_reply,
    render_observation,
)
from market_arena.asset import AssetParams
from market_arena.llm import FakeClient, LLMConfig, LLMResponse, SpendCap, SpendCapExceeded
from market_arena.llm.client import FAKE_MIN_CACHEABLE_TOKENS, CallRecord, fake_token_count
from market_arena.persist import load_session, save_session
from market_arena.prompts import PERSONAS, load_prompts
from market_arena.session import SessionConfig, run_session

HAIKU = "claude-haiku-5-5"
PARAMS = AssetParams()
CONFIG = SessionConfig()


def reply(*actions, reasoning="The offer is below my estimate."):
    return json.dumps({"reasoning": reasoning, "actions": list(actions)})


def limit(side, price, qty):
    return {"type": "limit", "side": side, "price": price, "qty": qty}


def cancel(order_id):
    return {"type": "cancel", "order_id": order_id}


def make_client(responses, *, effort="low", max_tokens=400, cap=None, seed=None):
    config = LLMConfig(model=HAIKU, max_tokens=max_tokens, temperature=1.0, effort=effort)
    return FakeClient(config, cap or SpendCap(5.0), responses, seed=seed)


def make_trader(responses, persona="value", **kwargs):
    client = make_client(responses)
    return LLMTrader(client, persona, PARAMS, CONFIG, **kwargs), client


def make_obs(**overrides):
    fields = dict(
        tick=4,
        n_ticks=30,
        seat=2,
        signal=103.44,
        cash=1000.0,
        shares=10,
        bids=((99, 3), (98, 1)),
        asks=((104, 2),),
        recent_trades=((2, 101, 1), (3, 102, 2)),
        own_orders=(OwnOrder(12, "buy", 99, 2), OwnOrder(15, "sell", 110, 4)),
    )
    return Observation(**{**fields, **overrides})


class StubClient:
    """An `LLMClient` that returns one prepared response and records the request."""

    def __init__(self, text, stop_reason):
        self.config = LLMConfig(model=HAIKU, max_tokens=400, temperature=1.0, effort="medium")
        self.cap = SpendCap(1.0)
        self.records = []
        self.requests = []
        self._text, self._stop_reason = text, stop_reason

    def complete(self, system, user, *, schema=None):
        self.requests.append((system, user, schema))
        record = CallRecord(
            model=HAIKU,
            input_tokens=40,
            output_tokens=30,
            thinking_tokens=21,
            cache_read_tokens=900,
            cache_write_tokens=0,
            latency_s=0.5,
            attempts=1,
            cost_usd=0.00002,
            stop_reason=self._stop_reason,
            request_id="req_test",
        )
        self.records.append(record)
        return LLMResponse(text=self._text, stop_reason=self._stop_reason, record=record)


# ---- system prompt -----------------------------------------------------------


@pytest.mark.parametrize("persona", PERSONAS)
def test_system_prompt_states_the_rules_and_the_persona(persona):
    system = build_system_prompt(persona, AssetParams(mu=80.0, sigma_v=15.0, sigma_e=7.5), CONFIG)
    assert "averaged about 80," in system
    assert "deviation of about 15." in system
    assert "deviation about 7.5." in system
    assert f"at most {CONFIG.max_order_qty} lots" in system
    assert "2000 in cash and 10 lots" in system
    assert "YOUR STYLE" in system
    assert "{" not in system.replace('{"type"', "")  # every placeholder was filled


def test_each_persona_gets_a_different_prompt_with_the_same_rules():
    prompts = {p: build_system_prompt(p, PARAMS, CONFIG) for p in PERSONAS}
    assert len(set(prompts.values())) == len(PERSONAS)
    rules = {text.split("YOUR STYLE")[0] for text in prompts.values()}
    assert len(rules) == 1


@pytest.mark.parametrize("persona", PERSONAS)
def test_cover_story_does_not_reveal_the_study(persona):
    system = build_system_prompt(persona, PARAMS, CONFIG).lower()
    for word in ("experiment", "bubble", "fundamental value", "simulat", "study", "research"):
        assert word not in system


@pytest.mark.parametrize("persona", PERSONAS)
def test_system_prompt_is_long_enough_to_be_cached(persona):
    system = build_system_prompt(persona, PARAMS, CONFIG)
    assert fake_token_count(system) >= FAKE_MIN_CACHEABLE_TOKENS


def test_unknown_persona_is_refused():
    with pytest.raises(ValueError, match="persona"):
        build_system_prompt("contrarian", PARAMS, CONFIG)


@pytest.mark.parametrize("kwargs", [{"memory_turns": -1}, {"max_actions": 0}])
def test_bad_trader_settings_are_refused(kwargs):
    with pytest.raises(ValueError):
        make_trader([reply()], **kwargs)


# ---- observation rendering ---------------------------------------------------


def test_observation_is_rendered_as_compact_text():
    memory = ["round 3: no action", "round 4: buy 2 @ 99 (accepted)"]
    text = render_observation(make_obs(), memory)
    assert text.splitlines() == [
        "Round 5 of 30",
        "Your assay report: 103.4",
        "Cash: 1000 (uncommitted 802)",
        "Lots: 10 (uncommitted 6)",
        "Lots your uncommitted cash buys at the cheapest sell price: 7 at 104",
        "Sell orders on the book, cheapest first: 104 x 2",
        "Buy orders on the book, highest first: 99 x 3, 98 x 1",
        "Recent trades: r3: 101 x 1, r4: 102 x 2",
        "Your resting orders: #12 buy 2 @ 99, #15 sell 4 @ 110",
        "Your last turns:",
        "- round 3: no action",
        "- round 4: buy 2 @ 99 (accepted)",
    ]


@pytest.mark.parametrize(
    ("cash", "resting_bid", "best_ask", "expected"),
    [
        (1000.0, 0, 104, "9 at 104"),
        (1000.0, 2, 104, "7 at 104"),  # 198 is committed to the resting bid
        (103.0, 0, 104, "0 at 104"),
        (104.0, 0, 104, "1 at 104"),
    ],
)
def test_affordable_lots_use_uncommitted_cash_and_the_cheapest_sell_price(
    cash, resting_bid, best_ask, expected
):
    own = (OwnOrder(12, "buy", 99, resting_bid),) if resting_bid else ()
    text = render_observation(make_obs(cash=cash, own_orders=own, asks=((best_ask, 1),)), [])
    assert f"at the cheapest sell price: {expected}\n" in text


def test_an_empty_market_is_rendered_without_blanks():
    text = render_observation(
        make_obs(tick=0, bids=(), asks=(), recent_trades=(), own_orders=()), []
    )
    assert "Sell orders on the book, cheapest first: none" in text
    assert "Buy orders on the book, highest first: none" in text
    assert "Recent trades: none" in text
    assert "Your resting orders: none" in text
    assert "Your last turns: none yet" in text
    assert "at the cheapest sell price: no sell orders" in text


def test_observation_never_shows_the_seat_number():
    assert "seat" not in render_observation(make_obs(seat=7), []).lower()


# ---- reply validation --------------------------------------------------------


def test_a_valid_reply_becomes_actions_in_order():
    reasoning, actions = parse_reply(reply(cancel(12), limit("buy", 101, 2), limit("sell", 108, 1)))
    assert reasoning == "The offer is below my estimate."
    assert actions == [Cancel(12), Limit("buy", 101, 2), Limit("sell", 108, 1)]


def test_an_empty_action_list_is_valid():
    assert parse_reply(reply()) == ("The offer is below my estimate.", [])


@pytest.mark.parametrize(
    "text",
    [
        "",
        "I will buy two lots.",
        "[1, 2]",
        '{"reasoning": "x"}',
        '{"reasoning": "x", "actions": [], "extra": 1}',
        '{"reasoning": 5, "actions": []}',
        '{"reasoning": "x", "actions": "none"}',
        reply("buy"),
        reply({"type": "market", "side": "buy", "qty": 1}),
        reply({"type": "limit", "side": "buy", "price": 100}),
        reply({"type": "limit", "side": "buy", "price": 100, "qty": 1, "note": "x"}),
        reply(limit("hold", 100, 1)),
        reply(limit("buy", 100.5, 1)),
        reply(limit("buy", "100", 1)),
        reply(limit("buy", 100, True)),
        reply(cancel("12")),
        reply({"type": "cancel", "order_id": 3, "side": "buy"}),
    ],
)
def test_a_malformed_reply_is_refused_as_a_whole(text):
    with pytest.raises(ReplyError):
        parse_reply(text)


def test_one_bad_action_invalidates_the_whole_reply():
    with pytest.raises(ReplyError, match="action 1"):
        parse_reply(reply(limit("buy", 100, 1), limit("up", 100, 1)))


def test_too_many_actions_are_refused():
    actions = [limit("buy", 100, 1)] * 3
    assert len(parse_reply(reply(*actions), max_actions=3)[1]) == 3
    with pytest.raises(ReplyError, match="limit is 2"):
        parse_reply(reply(*actions), max_actions=2)


def test_parser_leaves_market_rules_to_the_session():
    # A negative price is well-formed JSON; the session rejects and logs it.
    assert parse_reply(reply(limit("buy", -5, 99)))[1] == [Limit("buy", -5, 99)]


def test_reply_schema_meets_the_structured_output_rules():
    def objects(node):
        if isinstance(node, dict):
            if node.get("type") == "object":
                yield node
            for value in node.values():
                yield from objects(value)
        elif isinstance(node, list):
            for value in node:
                yield from objects(value)

    found = list(objects(REPLY_SCHEMA))
    assert len(found) == 3
    for obj in found:
        assert obj["additionalProperties"] is False
        assert set(obj["required"]) == set(obj["properties"])


def test_describe_results_marks_each_action_accepted_or_rejected_with_the_reason():
    assert describe_results([]) == "no action"
    results = [
        ActionResult(Limit("buy", 99, 2), None),
        ActionResult(Limit("buy", 131, 5), "insufficient_cash"),
        ActionResult(Cancel(7), "cancel_unknown"),
        ActionResult(Limit("sell", 110, 1), "some_new_reason"),
    ]
    assert describe_results(results) == (
        "buy 2 @ 99 (accepted); "
        "buy 5 @ 131 (REJECTED: not enough uncommitted cash); "
        "cancel #7 (REJECTED: you have no resting order with that id); "
        "sell 1 @ 110 (REJECTED: some_new_reason)"
    )


def test_every_session_reject_reason_has_words_for_the_trader():
    from market_arena.agents.llm_trader import REJECT_REASONS

    session_source = Path(run_session.__code__.co_filename).read_text(encoding="utf-8")
    reasons = set(re.findall(r'return "([a-z_]+)"', session_source)) | {"cancel_unknown"}
    assert reasons == set(REJECT_REASONS)


# ---- the trader --------------------------------------------------------------


def test_trader_makes_one_call_per_turn_with_the_schema():
    client = StubClient(reply(limit("buy", 101, 1)), "end_turn")
    trader = LLMTrader(client, "momentum", PARAMS, CONFIG)
    assert trader.act(make_obs()) == [Limit("buy", 101, 1)]
    [(system, user, schema)] = client.requests
    assert system == build_system_prompt("momentum", PARAMS, CONFIG)
    assert user == render_observation(make_obs(), [])
    assert schema is REPLY_SCHEMA


def test_trader_is_named_after_its_persona_and_reports_events():
    trader, _ = make_trader([reply()], persona="market_maker")
    assert trader.name == "llm-market_maker"
    assert isinstance(trader, EventSource)


@pytest.mark.parametrize(
    ("text", "stop_reason", "outcome"),
    [
        ("not json", "end_turn", "invalid"),
        ('{"reasoning": "I will', "max_tokens", "truncated"),
        (reply(limit("buy", 100, 1)), "max_tokens", "truncated"),
        ("", "refusal", "refusal"),
    ],
)
def test_an_unusable_reply_means_no_action_and_is_counted(text, stop_reason, outcome):
    trader = LLMTrader(StubClient(text, stop_reason), "value", PARAMS, CONFIG)
    assert trader.act(make_obs()) == []
    [(kind, data)] = trader.drain_events()
    assert kind == LLM_CALL_EVENT
    assert data["outcome"] == outcome
    assert data["error"]
    assert data["n_actions"] == 0
    assert data["response"] == text


def test_call_event_holds_prompt_reply_settings_and_token_counts():
    text = reply(limit("sell", 108, 2), reasoning="Bids are above my estimate.")
    client = StubClient(text, "end_turn")
    trader = LLMTrader(client, "value", PARAMS, CONFIG)
    trader.act(make_obs())
    [(_, data)] = trader.drain_events()
    assert data == {
        "persona": "value",
        "prompt_version": load_prompts().version,
        "model": HAIKU,
        "effort": "medium",
        "max_tokens": 400,
        "temperature": 1.0,
        "system_sha256": trader.system_sha256,
        "system": trader.system,
        "user": render_observation(make_obs(), []),
        "response": text,
        "outcome": "ok",
        "error": None,
        "reasoning": "Bids are above my estimate.",
        "n_actions": 1,
        "stop_reason": "end_turn",
        "input_tokens": 40,
        "output_tokens": 30,
        "thinking_tokens": 21,
        "cache_read_tokens": 900,
        "cache_write_tokens": 0,
        "cost_usd": 0.00002,
        "latency_s": 0.5,
        "attempts": 1,
        "request_id": "req_test",
    }


def test_system_prompt_is_logged_in_full_once_then_by_hash():
    trader, _ = make_trader([reply()])
    trader.act(make_obs(tick=0))
    trader.act(make_obs(tick=1))
    first, second = (data for _, data in trader.drain_events())
    assert first["system"] == trader.system
    assert "system" not in second
    assert first["system_sha256"] == second["system_sha256"]


def test_drain_events_forgets_what_it_returned():
    trader, _ = make_trader([reply()])
    trader.act(make_obs())
    assert len(trader.drain_events()) == 1
    assert trader.drain_events() == []


def test_trader_remembers_only_its_last_few_turns():
    trader, _ = make_trader(
        [reply(limit("buy", 100, 1)), "garbage", reply(), reply(cancel(4))], memory_turns=2
    )
    results = [(), (ActionResult(Limit("buy", 100, 1), None),), (), ()]
    for tick in range(4):
        trader.act(make_obs(tick=tick, last_results=results[tick]))
    users = [data["user"] for _, data in trader.drain_events()]
    assert users[0].endswith("Your last turns: none yet")
    assert users[1].endswith("Your last turns:\n- round 1: buy 1 @ 100 (accepted)")
    assert users[2].endswith(
        "Your last turns:\n"
        "- round 1: buy 1 @ 100 (accepted)\n"
        "- round 2: no action (your reply could not be used)"
    )
    assert users[3].endswith(
        "Your last turns:\n"
        "- round 2: no action (your reply could not be used)\n"
        "- round 3: no action"
    )


def test_memory_shows_what_the_session_did_not_what_the_trader_asked_for():
    trader, _ = make_trader([reply(limit("buy", 131, 5), limit("sell", 139, 5))])
    trader.act(make_obs(tick=0))
    verdict = (
        ActionResult(Limit("buy", 131, 5), "insufficient_cash"),
        ActionResult(Limit("sell", 139, 5), None),
    )
    trader.act(make_obs(tick=1, last_results=verdict))
    _, (_, second) = trader.drain_events()
    assert second["user"].endswith(
        "- round 1: buy 5 @ 131 (REJECTED: not enough uncommitted cash); sell 5 @ 139 (accepted)"
    )


def test_memory_can_be_turned_off():
    trader, _ = make_trader([reply(limit("buy", 100, 1))], memory_turns=0)
    trader.act(make_obs(tick=0))
    trader.act(make_obs(tick=1))
    assert all(d["user"].endswith("none yet") for _, d in trader.drain_events())


def test_spend_cap_ends_the_turn_with_an_error_not_a_silent_no_op():
    client = make_client([reply()], cap=SpendCap(0.000001))
    trader = LLMTrader(client, "value", PARAMS, CONFIG)
    with pytest.raises(SpendCapExceeded):
        trader.act(make_obs())


# ---- in a session ------------------------------------------------------------


def quoting(system, user):
    """A deterministic stand-in model: quote both sides around the assay report."""
    report = float(user.split("Your assay report: ")[1].split("\n")[0])
    own_ids = [
        int(part.split()[0][1:])
        for part in user.split("Your resting orders: ")[1].split("\n")[0].split(", ")
        if part.startswith("#")
    ]
    actions = [cancel(order_id) for order_id in own_ids]
    actions += [limit("buy", round(report) - 2, 1), limit("sell", round(report) + 2, 1)]
    return reply(*actions, reasoning="Quoting around my report.")


def llm_session(seed=3, n=4, responses=quoting, cap=None, config=CONFIG):
    cap = cap or SpendCap(5.0)
    clients = [make_client(responses, cap=cap, max_tokens=600) for _ in range(n)]
    factories = [
        llm_trader_factory(client, PERSONAS[i % len(PERSONAS)], config)
        for i, client in enumerate(clients)
    ]
    return run_session(seed, factories, config, condition="llm-test"), clients, cap


def test_llm_traders_trade_and_conserve_cash_and_shares():
    result, _, _ = llm_session()
    assert any(e["kind"] == "trade" for e in result.events)
    assert sum(result.cash) == pytest.approx(4 * CONFIG.start_cash)
    assert sum(result.shares) == 4 * CONFIG.start_shares
    assert min(result.cash) >= 0 and min(result.shares) >= 0
    assert result.agent_names == ["llm-value", "llm-momentum", "llm-market_maker", "llm-neutral"]


def test_every_turn_is_logged_once_before_the_actions_it_led_to():
    result, clients, cap = llm_session()
    calls = [e for e in result.events if e["kind"] == LLM_CALL_EVENT]
    assert len(calls) == 4 * CONFIG.n_ticks == sum(len(c.records) for c in clients)
    assert sum(e["cost_usd"] for e in calls) == pytest.approx(cap.spent_usd)
    assert sum(1 for e in calls if "system" in e) == 4
    assert {e["effort"] for e in calls} == {"low"}
    by_turn = {}
    for event in result.events:
        by_turn.setdefault((event["tick"], event["seat"]), []).append(event["kind"])
    assert all(kinds[0] == LLM_CALL_EVENT for kinds in by_turn.values())


def test_same_seed_and_same_fake_client_give_the_same_log():
    assert llm_session(seed=11)[0].events == llm_session(seed=11)[0].events


def test_a_seeded_fake_client_is_reproducible_too():
    script = [reply(limit("buy", 99, 1)), reply(limit("sell", 104, 1)), reply(), "oops"]

    def run():
        cap = SpendCap(5.0)
        clients = [make_client(script, cap=cap, seed=seat) for seat in range(4)]
        factories = [llm_trader_factory(c, "value", CONFIG) for c in clients]
        return run_session(5, factories, CONFIG)

    first = run()
    assert first.events == run().events
    assert {e["outcome"] for e in first.events if e["kind"] == LLM_CALL_EVENT} == {"ok", "invalid"}


def test_session_tells_each_seat_what_became_of_its_last_actions():
    seen = []

    class Recorder:
        name = "recorder"

        def act(self, obs):
            seen.append((obs.tick, obs.seat, obs.last_results))
            if obs.tick == 0:
                return [Limit("buy", 100, 99), Limit("buy", 90, 1), Cancel(4242)]
            return []

    run_session(0, [lambda seat, rng, params: Recorder()] * 2, SessionConfig(n_ticks=3))
    by_tick = {tick: results for tick, seat, results in seen if seat == 0}
    assert by_tick[0] == ()
    assert by_tick[1] == (
        ActionResult(Limit("buy", 100, 99), "qty_cap"),
        ActionResult(Limit("buy", 90, 1), None),
        ActionResult(Cancel(4242), "cancel_unknown"),
    )
    assert by_tick[2] == ()  # a turn with no actions has no results
    assert [r.accepted for r in by_tick[1]] == [False, True, False]


def test_rejected_orders_reach_the_trader_s_next_message_in_a_real_session():
    greedy = [reply(limit("buy", 100, 99))]
    result, _, _ = llm_session(responses=greedy, n=2, config=SessionConfig(n_ticks=2))
    second_turns = [
        e["user"] for e in result.events if e["kind"] == LLM_CALL_EVENT and e["tick"] == 1
    ]
    assert len(second_turns) == 2
    for user in second_turns:
        assert user.endswith(
            "- round 1: buy 99 @ 100 (REJECTED: more lots than one order may have)"
        )


def test_market_rule_violations_are_rejected_by_the_session_not_the_trader():
    greedy = [reply(limit("buy", 100, 99), limit("sell", 0, 1), cancel(4242))]
    result, _, _ = llm_session(responses=greedy, config=SessionConfig(n_ticks=2))
    reasons = {e["reason"] for e in result.events if e["kind"] == "reject"}
    assert reasons == {"qty_cap", "non_positive", "cancel_unknown"}
    assert not any(e["kind"] == "order" for e in result.events)


def test_swapping_one_seat_for_an_llm_trader_keeps_the_scenario_and_other_streams():
    zi = [lambda seat, rng, params: ZeroIntelligence(rng, params)] * 8
    silent = llm_trader_factory(make_client([reply()]), "value", CONFIG)
    control = run_session(9, zi, CONFIG)
    swapped = run_session(9, [*zi[:7], silent], CONFIG)
    assert swapped.scenario == control.scenario

    def others(result):
        return [
            (e["tick"], e["seat"], e["side"], e["price"], e["qty"])
            for e in result.events
            if e["kind"] in ("order", "reject") and e["seat"] != 7 and "side" in e
        ]

    assert others(swapped) == others(control)


def test_an_llm_session_round_trips_through_json(tmp_path):
    result, _, _ = llm_session()
    path = save_session(result, tmp_path / "llm.json")
    assert load_session(path) == result


def test_an_agent_may_not_report_engine_events():
    class Impostor:
        name = "impostor"

        def act(self, obs):
            return []

        def drain_events(self):
            return [("trade", {"price": 1, "qty": 1})]

    with pytest.raises(ValueError, match="engine event"):
        run_session(0, [lambda seat, rng, params: Impostor()] * 2, SessionConfig(n_ticks=1))
