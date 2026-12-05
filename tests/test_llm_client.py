import logging
import os
import socket
import threading

import anthropic
import httpx2
import pytest

from market_arena.llm import (
    AnthropicClient,
    CallTimeout,
    FakeClient,
    LLMConfig,
    SpendCap,
    SpendCapExceeded,
    load_price_table,
)
from market_arena.llm.client import (
    FAKE_MIN_CACHEABLE_TOKENS,
    PROMPT_OVERHEAD_TOKENS,
    fake_token_count,
    is_retryable,
)

HAIKU = "claude-haiku-5-5"
SYSTEM = "You trade a commodity."
USER = "tick 3: what do you do?"
LONG_SYSTEM = "rule " * (FAKE_MIN_CACHEABLE_TOKENS * 4)  # well over the cache minimum
REQUEST = httpx2.Request("POST", "https://api.anthropic.com/v1/messages")


def make_config(**overrides):
    fields = dict(model=HAIKU, max_tokens=200, temperature=1.0, effort="low")
    return LLMConfig(**{**fields, **overrides})


def make_message(text="ok", *, usage=None, stop_reason="end_turn", content=None):
    return anthropic.types.Message.model_validate(
        {
            "id": "msg_test",
            "type": "message",
            "role": "assistant",
            "model": HAIKU,
            "content": content if content is not None else [{"type": "text", "text": text}],
            "stop_reason": stop_reason,
            "stop_sequence": None,
            "usage": usage
            or {
                "input_tokens": 12,
                "output_tokens": 5,
                "cache_read_input_tokens": 600,
                "cache_creation_input_tokens": 0,
            },
        }
    )


def status_error(cls, status, *, headers=None, body=None):
    response = httpx2.Response(status, headers=headers or {}, request=REQUEST)
    return cls("boom", response=response, body=body)


class StubSDK:
    """Stands in for `anthropic.Anthropic`: plays scripted outcomes in order."""

    def __init__(self, *outcomes):
        self.outcomes = list(outcomes)
        self.calls = []
        self.messages = self

    def create(self, **kwargs):
        self.calls.append(kwargs)
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


class FakeTime:
    """A clock that only moves when told to, and a sleep that records delays."""

    def __init__(self):
        self.now = 100.0
        self.sleeps = []

    def clock(self):
        return self.now

    def sleep(self, seconds):
        self.sleeps.append(seconds)
        self.now += seconds


def make_client(*outcomes, config=None, cap=None):
    sdk, fake_time = StubSDK(*outcomes), FakeTime()
    client = AnthropicClient(
        config or make_config(),
        cap or SpendCap(1.0),
        sdk_client=sdk,
        sleep=fake_time.sleep,
        clock=fake_time.clock,
    )
    return client, sdk, fake_time


# ---- the test environment itself ---------------------------------------------


def test_tests_cannot_see_credentials_or_open_sockets():
    assert "ANTHROPIC_API_KEY" not in os.environ
    assert "ANTHROPIC_AUTH_TOKEN" not in os.environ
    with pytest.raises(RuntimeError, match="network"):
        socket.create_connection(("api.anthropic.com", 443), timeout=1)


# ---- config ------------------------------------------------------------------


def test_max_tokens_temperature_and_effort_must_be_given_explicitly():
    for missing in ("max_tokens", "temperature", "effort"):
        fields = dict(model=HAIKU, max_tokens=200, temperature=1.0, effort="low")
        del fields[missing]
        with pytest.raises(TypeError, match=missing):
            LLMConfig(**fields)


def test_temperature_other_than_the_api_default_is_refused():
    for value in (0.0, 0.7):
        with pytest.raises(ValueError, match="temperature"):
            make_config(temperature=value)


@pytest.mark.parametrize(
    "overrides",
    [
        {"max_tokens": 0},
        {"effort": "extreme"},
        {"cache_ttl": "2h"},
        {"max_retries": -1},
        {"backoff_base_s": 0.0},
        {"backoff_base_s": 5.0, "backoff_max_s": 1.0},
        {"timeout_s": 0.0},
    ],
)
def test_bad_config_values_are_refused(overrides):
    with pytest.raises(ValueError):
        make_config(**overrides)


def test_a_model_without_prices_is_refused_before_any_call():
    with pytest.raises(ValueError, match="prices.toml"):
        make_client(config=make_config(model="claude-unpriced"))


# ---- the request -------------------------------------------------------------


def test_request_caches_the_system_prompt_and_sets_tokens_and_effort_explicitly():
    client, sdk, _ = make_client(make_message())
    client.complete(SYSTEM, USER)
    (request,) = sdk.calls
    assert request["model"] == HAIKU
    assert request["max_tokens"] == 200
    assert request["output_config"] == {"effort": "low"}
    assert request["thinking"] == {"type": "adaptive"}
    assert request["system"] == [
        {"type": "text", "text": SYSTEM, "cache_control": {"type": "ephemeral", "ttl": "5m"}}
    ]
    assert request["messages"] == [{"role": "user", "content": USER}]


def test_a_schema_is_sent_as_the_structured_output_format_next_to_effort():
    schema = {"type": "object", "properties": {}, "required": [], "additionalProperties": False}
    client, sdk, _ = make_client(make_message("{}"))
    client.complete(SYSTEM, USER, schema=schema)
    assert sdk.calls[0]["output_config"] == {
        "effort": "low",
        "format": {"type": "json_schema", "schema": schema},
    }


def test_without_a_schema_no_output_format_is_sent():
    client, sdk, _ = make_client(make_message())
    client.complete(SYSTEM, USER)
    assert sdk.calls[0]["output_config"] == {"effort": "low"}


def test_thinking_tokens_are_recorded_when_the_api_reports_them():
    usage = {
        "input_tokens": 12,
        "output_tokens": 50,
        "output_tokens_details": {"thinking_tokens": 37},
    }
    client, _, _ = make_client(make_message(usage=usage), make_message())
    assert client.complete(SYSTEM, USER).record.thinking_tokens == 37
    assert client.complete(SYSTEM, USER).record.thinking_tokens is None


def test_fake_accepts_a_schema_and_reports_no_thinking():
    fake = FakeClient(make_config(), SpendCap(1.0), ["not json"])
    response = fake.complete(SYSTEM, USER, schema={"type": "object"})
    assert response.text == "not json"
    assert response.record.thinking_tokens == 0


def test_request_never_sends_sampling_parameters():
    client, sdk, _ = make_client(make_message())
    client.complete(SYSTEM, USER)
    assert not {"temperature", "top_p", "top_k"} & set(sdk.calls[0])


def test_one_hour_cache_ttl_is_sent_when_configured():
    client, sdk, _ = make_client(make_message(), config=make_config(cache_ttl="1h"))
    client.complete(SYSTEM, USER)
    assert sdk.calls[0]["system"][0]["cache_control"] == {"type": "ephemeral", "ttl": "1h"}


def test_default_sdk_client_has_its_own_retries_off(monkeypatch):
    built = {}

    def fake_anthropic(**kwargs):
        built.update(kwargs)
        return StubSDK()

    monkeypatch.setattr(anthropic, "Anthropic", fake_anthropic)
    AnthropicClient(make_config(timeout_s=30.0), SpendCap(1.0))
    assert built == {"max_retries": 0, "timeout": 30.0}


# ---- the response and its record ---------------------------------------------


def test_record_holds_model_token_counts_latency_and_cost():
    usage = {
        "input_tokens": 40,
        "output_tokens": 25,
        "cache_read_input_tokens": 900,
        "cache_creation_input_tokens": 100,
    }
    client, sdk, fake_time = make_client(make_message("buy", usage=usage))
    original_create = sdk.create

    def slow_create(**kwargs):
        fake_time.now += 1.5
        return original_create(**kwargs)

    sdk.create = slow_create
    response = client.complete(SYSTEM, USER)

    record = response.record
    assert response.text == "buy"
    assert (record.model, record.attempts, record.stop_reason) == (HAIKU, 1, "end_turn")
    assert (record.input_tokens, record.output_tokens) == (40, 25)
    assert (record.cache_read_tokens, record.cache_write_tokens) == (900, 100)
    assert record.latency_s == pytest.approx(1.5)
    assert record.cost_usd == pytest.approx(
        (40 * 0.10 + 25 * 0.50 + 900 * 0.01 + 100 * 0.125) / 1e6
    )
    assert client.records == [record]
    assert client.cap.spent_usd == pytest.approx(record.cost_usd)


def test_missing_cache_fields_count_as_zero():
    usage = {"input_tokens": 9, "output_tokens": 3}
    client, _, _ = make_client(make_message(usage=usage))
    record = client.complete(SYSTEM, USER).record
    assert (record.cache_read_tokens, record.cache_write_tokens) == (0, 0)


def test_text_is_taken_from_text_blocks_not_thinking_blocks():
    content = [
        {"type": "thinking", "thinking": "", "signature": "sig"},
        {"type": "text", "text": '{"actions": '},
        {"type": "text", "text": "[]}"},
    ]
    client, _, _ = make_client(make_message(content=content))
    assert client.complete(SYSTEM, USER).text == '{"actions": []}'


def test_a_refusal_returns_empty_text_and_is_still_recorded():
    client, _, _ = make_client(make_message(content=[], stop_reason="refusal"))
    response = client.complete(SYSTEM, USER)
    assert (response.text, response.stop_reason) == ("", "refusal")
    assert client.records[0].stop_reason == "refusal"


def test_warns_once_when_the_prompt_cache_is_not_working(caplog):
    usage = {"input_tokens": 9, "output_tokens": 3}
    client, _, _ = make_client(make_message(usage=usage), make_message(usage=usage))
    with caplog.at_level(logging.WARNING, logger="market_arena.llm.client"):
        client.complete(SYSTEM, USER)
        client.complete(SYSTEM, USER)
    assert len([r for r in caplog.records if "cache" in r.message]) == 1


# ---- retries -----------------------------------------------------------------


def test_rate_limit_is_retried_with_exponential_backoff():
    limited = status_error(anthropic.RateLimitError, 429)
    client, sdk, fake_time = make_client(limited, limited, limited, make_message("done"))
    response = client.complete(SYSTEM, USER)
    assert response.text == "done"
    assert response.record.attempts == 4
    assert fake_time.sleeps == [1.0, 2.0, 4.0]
    assert response.record.latency_s == pytest.approx(7.0)
    assert len(sdk.calls) == 4


@pytest.mark.parametrize(
    "error",
    [
        status_error(anthropic.InternalServerError, 500),
        status_error(anthropic.InternalServerError, 529),
        status_error(anthropic.APIStatusError, 408),
        status_error(anthropic.ConflictError, 409),
        anthropic.APIConnectionError(request=REQUEST),
        anthropic.APITimeoutError(REQUEST),
    ],
)
def test_transient_errors_are_retried(error):
    client, sdk, fake_time = make_client(error, make_message())
    assert client.complete(SYSTEM, USER).record.attempts == 2
    assert fake_time.sleeps == [1.0]


@pytest.mark.parametrize(
    "error",
    [
        status_error(anthropic.BadRequestError, 400),
        status_error(anthropic.AuthenticationError, 401),
        status_error(anthropic.PermissionDeniedError, 403),
        status_error(anthropic.NotFoundError, 404),
        status_error(anthropic.APIStatusError, 413),
    ],
)
def test_other_errors_are_raised_at_once_without_retrying(error):
    client, sdk, fake_time = make_client(error, make_message())
    with pytest.raises(type(error)):
        client.complete(SYSTEM, USER)
    assert len(sdk.calls) == 1
    assert fake_time.sleeps == []
    assert client.records == []
    assert client.cap.spent_usd == 0.0


def test_an_exhausted_account_spend_limit_is_not_retried():
    body = {"error": {"details": {"error_code": "enforced_spend_limit_reached"}}}
    error = status_error(anthropic.RateLimitError, 429, body=body)
    assert is_retryable(error) is False
    client, sdk, fake_time = make_client(error, make_message())
    with pytest.raises(anthropic.RateLimitError):
        client.complete(SYSTEM, USER)
    assert fake_time.sleeps == []


def test_the_server_can_overrule_the_default_retry_decision():
    no = status_error(anthropic.InternalServerError, 500, headers={"x-should-retry": "false"})
    yes = status_error(anthropic.BadRequestError, 400, headers={"x-should-retry": "true"})
    assert is_retryable(no) is False
    assert is_retryable(yes) is True


def test_gives_up_after_max_retries_and_raises_the_last_error():
    error = status_error(anthropic.InternalServerError, 503)
    client, sdk, fake_time = make_client(*[error] * 3, config=make_config(max_retries=2))
    with pytest.raises(anthropic.InternalServerError):
        client.complete(SYSTEM, USER)
    assert len(sdk.calls) == 3
    assert fake_time.sleeps == [1.0, 2.0]
    assert client.records == []


def test_max_retries_zero_means_a_single_attempt():
    error = status_error(anthropic.RateLimitError, 429)
    client, sdk, fake_time = make_client(error, config=make_config(max_retries=0))
    with pytest.raises(anthropic.RateLimitError):
        client.complete(SYSTEM, USER)
    assert len(sdk.calls) == 1


def test_backoff_is_capped_and_waits_at_least_retry_after():
    capped_config = make_config(backoff_base_s=4.0, backoff_max_s=10.0)
    error = status_error(anthropic.RateLimitError, 429)
    client, _, fake_time = make_client(error, error, error, make_message(), config=capped_config)
    client.complete(SYSTEM, USER)
    assert fake_time.sleeps == [4.0, 8.0, 10.0]

    patient = status_error(anthropic.RateLimitError, 429, headers={"retry-after": "7"})
    unparseable = status_error(anthropic.RateLimitError, 429, headers={"retry-after": "soon"})
    client, _, fake_time = make_client(patient, unparseable, make_message())
    client.complete(SYSTEM, USER)
    assert fake_time.sleeps == [7.0, 2.0]


# ---- hard deadline -----------------------------------------------------------


class SlowSDK:
    """Blocks on the first `slow` calls until released, then answers at once."""

    def __init__(self, slow):
        self.slow = slow
        self.calls = 0
        self.release = threading.Event()
        self.messages = self

    def create(self, **kwargs):
        self.calls += 1
        if self.calls <= self.slow:
            self.release.wait(timeout=5)
        return make_message("late" if self.calls <= self.slow else "on time")


def slow_client(slow, **overrides):
    sdk, fake_time = SlowSDK(slow), FakeTime()
    config = make_config(timeout_s=0.05, **overrides)
    client = AnthropicClient(
        config, SpendCap(1.0), sdk_client=sdk, sleep=fake_time.sleep, clock=fake_time.clock
    )
    return client, sdk, fake_time


def test_an_attempt_past_its_deadline_is_abandoned_and_retried():
    client, sdk, fake_time = slow_client(slow=1)
    try:
        response = client.complete(SYSTEM, USER)
    finally:
        sdk.release.set()
    assert response.text == "on time"
    assert response.record.attempts == 2
    assert fake_time.sleeps == [1.0]


def test_deadline_on_every_attempt_raises_call_timeout_after_the_retries():
    client, sdk, fake_time = slow_client(slow=99, max_retries=2)
    try:
        with pytest.raises(CallTimeout, match="0.05 s"):
            client.complete(SYSTEM, USER)
    finally:
        sdk.release.set()
    assert sdk.calls == 3
    assert fake_time.sleeps == [1.0, 2.0]
    assert client.records == [] and client.cap.spent_usd == 0


def test_the_default_deadline_is_120_seconds():
    assert make_config().timeout_s == 120.0


def test_call_timeout_is_retryable():
    assert is_retryable(CallTimeout("slow"))


def test_an_error_inside_the_attempt_thread_reaches_the_caller():
    error = status_error(anthropic.BadRequestError, 400)
    client, _, _ = make_client(error)
    with pytest.raises(anthropic.BadRequestError):
        client.complete(SYSTEM, USER)


# ---- spend cap ---------------------------------------------------------------


def test_spend_cap_raises_before_the_request_is_sent():
    config = make_config()
    worst_case = load_price_table().worst_case_cost(
        HAIKU, len(SYSTEM) + len(USER) + PROMPT_OVERHEAD_TOKENS, config.max_tokens, "5m"
    )
    client, sdk, _ = make_client(make_message(), cap=SpendCap(worst_case * 0.999), config=config)
    assert client.worst_case_cost(SYSTEM, USER) == pytest.approx(worst_case)
    with pytest.raises(SpendCapExceeded, match="cap"):
        client.complete(SYSTEM, USER)
    assert sdk.calls == []
    assert client.cap.spent_usd == 0.0


def test_a_call_that_exactly_fits_the_cap_is_allowed():
    client, sdk, _ = make_client(make_message())
    client.cap = SpendCap(client.worst_case_cost(SYSTEM, USER))
    client.complete(SYSTEM, USER)
    assert len(sdk.calls) == 1


def test_cap_stops_a_run_partway_and_spending_never_passes_it():
    cap = SpendCap(0.0005)
    client = FakeClient(make_config(), cap, ["hold"])
    with pytest.raises(SpendCapExceeded):
        for _ in range(10_000):
            client.complete(SYSTEM, USER)
    assert 0 < len(client.records) < 10_000
    assert cap.spent_usd <= cap.limit_usd
    assert cap.spent_usd == pytest.approx(sum(r.cost_usd for r in client.records))


def test_a_reservation_counts_against_the_cap_until_it_is_settled():
    cap = SpendCap(1.0)
    cap.reserve(0.6)
    with pytest.raises(SpendCapExceeded, match="0.400000"):
        cap.reserve(0.5)
    cap.settle(0.6, 0.1)
    cap.reserve(0.5)
    assert cap.spent_usd == pytest.approx(0.1)


def test_a_failed_call_gives_its_reservation_back():
    cap = SpendCap(1.0)
    client = FakeClient(make_config(max_tokens=2), cap, ["far too long a reply"])
    with pytest.raises(ValueError):
        client.complete(SYSTEM, USER)
    cap.reserve(1.0)

    error = status_error(anthropic.BadRequestError, 400)
    real, _, _ = make_client(error, cap=SpendCap(1.0))
    with pytest.raises(anthropic.BadRequestError):
        real.complete(SYSTEM, USER)
    real.cap.reserve(1.0)


def test_parallel_calls_never_pass_the_cap():
    cap = SpendCap(0.01)
    clients = [FakeClient(make_config(), cap, ["hold"]) for _ in range(8)]

    def spend(client):
        try:
            for _ in range(2_000):
                client.complete(SYSTEM, USER)
        except SpendCapExceeded:
            pass

    threads = [threading.Thread(target=spend, args=(client,)) for client in clients]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert 0 < cap.spent_usd <= cap.limit_usd
    assert cap.spent_usd == pytest.approx(sum(r.cost_usd for c in clients for r in c.records))


def test_one_cap_is_shared_across_clients():
    cap = SpendCap(1.0)
    a = FakeClient(make_config(), cap, ["a"])
    b = FakeClient(make_config(), cap, ["b"])
    a.complete(SYSTEM, USER)
    b.complete(SYSTEM, USER)
    assert cap.spent_usd == pytest.approx(a.records[0].cost_usd + b.records[0].cost_usd)
    assert cap.remaining_usd == pytest.approx(1.0 - cap.spent_usd)


def test_byte_length_bounds_the_prompt_for_non_ascii_text():
    client = FakeClient(make_config(), SpendCap(1.0), ["ok"])
    ascii_bound = client.worst_case_cost("a" * 100, "")
    wide_bound = client.worst_case_cost("€" * 100, "")  # three bytes each
    assert wide_bound > ascii_bound


def test_spend_cap_must_be_positive():
    for limit in (0.0, -1.0):
        with pytest.raises(ValueError):
            SpendCap(limit)


def test_a_cost_above_its_bound_is_logged(caplog):
    # Only possible if the API reports more tokens than the byte bound allows.
    usage = {"input_tokens": 10_000_000, "output_tokens": 1}
    client, _, _ = make_client(make_message(usage=usage), cap=SpendCap(100.0))
    with caplog.at_level(logging.WARNING, logger="market_arena.llm.client"):
        client.complete(SYSTEM, USER)
    assert any("above its pre-call bound" in r.message for r in caplog.records)


# ---- FakeClient --------------------------------------------------------------


def test_fake_plays_scripted_responses_in_order_and_wraps():
    client = FakeClient(make_config(), SpendCap(1.0), ["a", "b", "c"])
    assert [client.complete(SYSTEM, USER).text for _ in range(5)] == ["a", "b", "c", "a", "b"]


def test_fake_with_the_same_seed_and_script_gives_the_same_replies_and_records():
    script = ["buy", "sell", "hold", "cancel"]

    def run(seed):
        client = FakeClient(make_config(), SpendCap(1.0), script, seed=seed)
        replies = [client.complete(LONG_SYSTEM, f"tick {i}").text for i in range(40)]
        return replies, client.records

    assert run(7) == run(7)
    assert run(7)[0] != run(8)[0]
    assert set(run(7)[0]) <= set(script)


def test_fake_accepts_a_function_of_the_prompts():
    client = FakeClient(make_config(), SpendCap(1.0), lambda system, user: user.upper())
    assert client.complete(SYSTEM, "tick 1").text == "TICK 1"


def test_fake_record_is_deterministic_and_costed_from_the_price_table():
    client = FakeClient(make_config(), SpendCap(1.0), ["hold"])
    record = client.complete(SYSTEM, USER).record
    tokens_in = fake_token_count(SYSTEM) + fake_token_count(USER)
    assert (record.input_tokens, record.output_tokens) == (tokens_in, 1)
    assert (record.cache_read_tokens, record.cache_write_tokens) == (0, 0)
    assert (record.latency_s, record.attempts, record.request_id) == (0.0, 1, None)
    assert record.cost_usd == pytest.approx((tokens_in * 0.10 + 1 * 0.50) / 1e6)


def test_fake_writes_a_long_system_prompt_to_cache_once_then_reads_it():
    client = FakeClient(make_config(), SpendCap(1.0), ["hold"])
    first = client.complete(LONG_SYSTEM, USER).record
    second = client.complete(LONG_SYSTEM, USER).record
    system_tokens = fake_token_count(LONG_SYSTEM)
    assert (first.cache_write_tokens, first.cache_read_tokens) == (system_tokens, 0)
    assert (second.cache_write_tokens, second.cache_read_tokens) == (0, system_tokens)
    assert first.input_tokens == second.input_tokens == fake_token_count(USER)
    assert second.cost_usd < first.cost_usd


def test_fake_refuses_a_scripted_reply_longer_than_max_tokens():
    client = FakeClient(make_config(max_tokens=2), SpendCap(1.0), ["far too long a reply"])
    with pytest.raises(ValueError, match="max_tokens"):
        client.complete(SYSTEM, USER)


def test_fake_needs_at_least_one_response():
    with pytest.raises(ValueError, match="empty"):
        FakeClient(make_config(), SpendCap(1.0), [])


def test_fake_token_count_rounds_up():
    assert [fake_token_count(s) for s in ("", "a", "abcd", "abcde")] == [0, 1, 1, 2]
