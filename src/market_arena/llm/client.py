"""A thin, budgeted wrapper around the Anthropic Messages API, and a fake of it.

`AnthropicClient` sends one system prompt and one user message and returns the
reply text with a `CallRecord` of what the call used and cost. `FakeClient`
has the same interface, makes no network calls, and is what every test uses.

What the wrapper guarantees:

- **Prompt caching.** The system prompt is sent as a cached block, so the
  fixed rules text is billed at the cache-read rate after the first call.
  Prompts shorter than the model's minimum (512 tokens on the current models)
  are silently not cached by the API; the client logs a warning when a call
  shows no cache activity.
- **Retries.** Only rate limits and transient failures (5xx, overload,
  timeouts, connection errors) are retried, with exponential backoff. Bad
  requests, authentication failures and an exhausted account spend limit are
  raised at once.
- **A hard deadline per attempt.** Each attempt runs in its own thread and
  is given `timeout_s` seconds (120 by default) of wall-clock time. An
  attempt that has not returned by then is abandoned with `CallTimeout`,
  which is retried like any other timeout. The SDK's own timeout applies to
  each network phase separately and does not bound the whole call. An
  abandoned request may still complete on the server and be billed; that
  cost cannot be seen from here and is not in the accounts.
- **Accounting.** Every call appends a `CallRecord`: model, uncached input,
  output, thinking, cache-read and cache-write tokens, latency, attempts and
  cost. Thinking tokens are part of the output count, not an addition to it.
- **Structured replies.** `complete(..., schema=...)` sends the JSON schema
  as `output_config.format`, so the reply text is JSON that matches it. The
  guarantee does not cover refusals or replies cut off by `max_tokens`;
  callers still validate.
- **Spend cap.** Before each call the client computes the most the call could
  cost and raises `SpendCapExceeded` if that would take the run past its cap.
  The check happens before any request is sent.

Sampling temperature. The current API (version 2026-10-21, sent by SDK 2.x)
rejects the `temperature` parameter on every model, and Claude Haiku 5.5 and
Sonnet 5.5 never accepted a non-default value. Requests therefore sample at
the API default of 1.0. `LLMConfig.temperature` must still be given
explicitly, and must be 1.0, so that the setting is written down in every
config and log; it is never sent. One consequence: sessions with a real model
are not reproducible from their seed. They are reproducible only from their
saved logs.
"""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Literal, Protocol

import anthropic
import numpy as np

from market_arena.llm.pricing import CacheTTL, PriceTable, TokenUsage, load_price_table

logger = logging.getLogger(__name__)

Effort = Literal["low", "medium", "high", "xhigh", "max"]

DEFAULT_MODEL = "claude-haiku-5-5"
# The effort every experiment uses unless a cell says otherwise. `LLMConfig`
# still has no default: each call site passes this, or its own value.
DEFAULT_EFFORT: Effort = "medium"
COMPARISON_MODEL = "claude-sonnet-5-5"

# The only sampling temperature the API offers; see the module docstring.
API_TEMPERATURE = 1.0

# A token is at least one byte of text, so the UTF-8 length of the prompt is
# a true upper bound on its token count. This allowance covers the few tokens
# the API adds to frame the system prompt and the message.
PROMPT_OVERHEAD_TOKENS = 64

_EFFORTS = ("low", "medium", "high", "xhigh", "max")
JSONSchema = Mapping[str, object]
_CACHE_TTLS = ("5m", "1h")
_TRANSIENT_STATUS_CODES = (408, 409)  # request timeout, lock conflict
_SERVER_ERROR_FLOOR = 500
_SPEND_LIMIT_ERROR_CODE = "enforced_spend_limit_reached"

# FakeClient's stand-in tokenizer and cache rule.
FAKE_BYTES_PER_TOKEN = 4
FAKE_MIN_CACHEABLE_TOKENS = 512


class SpendCapExceeded(RuntimeError):
    """Raised before a call that could take the run past its spend cap."""


class CallTimeout(TimeoutError):
    """One attempt did not return within the hard per-attempt deadline."""


@dataclass(frozen=True)
class LLMConfig:
    """How to call the model. Fields without defaults must be chosen explicitly.

    Args:
        model: Model ID; it must have an entry in the price table.
        max_tokens: Hard limit on output tokens per call, thinking included.
        temperature: Must be 1.0, the API's fixed sampling temperature. It is
            recorded, not sent; see the module docstring.
        effort: How much the model thinks. Sent on every call, because the
            API default differs between models.
        cache_ttl: Lifetime of the cached system prompt.
        max_retries: Retries after the first attempt, for retryable errors.
        backoff_base_s: Delay before the first retry; doubles each retry.
        backoff_max_s: Upper limit on any single delay.
        timeout_s: Hard wall-clock limit on one attempt, in seconds. Also
            given to the SDK as its own per-phase timeout.

    Raises:
        ValueError: If a field is outside its allowed range.
    """

    model: str
    max_tokens: int
    temperature: float
    effort: Effort
    cache_ttl: CacheTTL = "5m"
    max_retries: int = 4
    backoff_base_s: float = 1.0
    backoff_max_s: float = 60.0
    timeout_s: float = 120.0

    def __post_init__(self) -> None:
        """Validate the fields."""
        if self.temperature != API_TEMPERATURE:
            raise ValueError(
                f"temperature must be {API_TEMPERATURE}: the API no longer accepts a "
                "temperature parameter, so every request samples at the default"
            )
        if self.max_tokens < 1:
            raise ValueError("max_tokens must be at least 1")
        if self.effort not in _EFFORTS:
            raise ValueError(f"effort must be one of {_EFFORTS}")
        if self.cache_ttl not in _CACHE_TTLS:
            raise ValueError(f"cache_ttl must be one of {_CACHE_TTLS}")
        if self.max_retries < 0:
            raise ValueError("max_retries must not be negative")
        if self.backoff_base_s <= 0 or self.backoff_max_s < self.backoff_base_s:
            raise ValueError("need 0 < backoff_base_s <= backoff_max_s")
        if self.timeout_s <= 0:
            raise ValueError("timeout_s must be positive")


class SpendCap:
    """A hard dollar limit for one run, shared by every client in that run.

    Args:
        limit_usd: The most the run may spend.

    Raises:
        ValueError: If the limit is not positive.
    """

    def __init__(self, limit_usd: float) -> None:
        if limit_usd <= 0:
            raise ValueError("limit_usd must be positive")
        self.limit_usd = limit_usd
        self._spent_usd = 0.0
        self._reserved_usd = 0.0
        self._lock = threading.Lock()

    @property
    def spent_usd(self) -> float:
        """Total cost recorded so far."""
        return self._spent_usd

    @property
    def remaining_usd(self) -> float:
        """How much of the cap is left."""
        return self.limit_usd - self._spent_usd

    def reserve(self, worst_case_usd: float) -> None:
        """Set aside the most a call could cost, before it is sent.

        Money spent plus money reserved by calls still in flight never
        passes the limit, so the cap holds when sessions run in parallel.

        Raises:
            SpendCapExceeded: If the reservation would pass the cap.
        """
        with self._lock:
            available = self.limit_usd - self._spent_usd - self._reserved_usd
            if worst_case_usd > available:
                raise SpendCapExceeded(
                    f"next call could cost up to ${worst_case_usd:.6f}, but only "
                    f"${available:.6f} of the ${self.limit_usd:.2f} cap is left"
                )
            self._reserved_usd += worst_case_usd

    def settle(self, reserved_usd: float, cost_usd: float) -> None:
        """Give back a reservation and record what the call actually cost.

        A call that failed settles with a cost of zero.
        """
        with self._lock:
            self._reserved_usd = max(0.0, self._reserved_usd - reserved_usd)
            self._spent_usd += cost_usd


@dataclass(frozen=True)
class CallRecord:
    """What one completed call used and cost."""

    model: str
    input_tokens: int  # prompt tokens billed at the full input rate
    output_tokens: int  # includes thinking tokens
    thinking_tokens: int | None  # part of output_tokens; None if the API did not report it
    cache_read_tokens: int
    cache_write_tokens: int
    latency_s: float  # first attempt to final response, backoff included
    attempts: int
    cost_usd: float
    stop_reason: str | None
    request_id: str | None


@dataclass(frozen=True)
class LLMResponse:
    """The model's reply text and the record of the call that produced it.

    `text` is empty when the model declined (`stop_reason == "refusal"`) or
    used all of `max_tokens` on thinking. Callers should check `stop_reason`.
    """

    text: str
    stop_reason: str | None
    record: CallRecord


class LLMClient(Protocol):
    """The interface shared by `AnthropicClient` and `FakeClient`."""

    config: LLMConfig
    cap: SpendCap
    records: list[CallRecord]

    def complete(self, system: str, user: str, *, schema: JSONSchema | None = None) -> LLMResponse:
        """Send one system prompt and one user message; return the reply.

        With `schema`, the reply text is JSON constrained to that schema.
        """
        ...

    def worst_case_cost(self, system: str, user: str) -> float:
        """The most a call with these prompts could cost, in USD."""
        ...


class _BudgetedClient:
    """Spend-cap check and call accounting shared by the real and fake clients."""

    def __init__(self, config: LLMConfig, cap: SpendCap, prices: PriceTable | None) -> None:
        self.config = config
        self.cap = cap
        self.prices = prices if prices is not None else load_price_table()
        self.records: list[CallRecord] = []
        self.prices.tier(config.model, 0)  # fail now, not mid-run, on an unpriced model

    def worst_case_cost(self, system: str, user: str) -> float:
        """The most a call with these prompts could cost, in USD."""
        prompt_bound = (
            len(system.encode("utf-8")) + len(user.encode("utf-8")) + PROMPT_OVERHEAD_TOKENS
        )
        return self.prices.worst_case_cost(
            self.config.model, prompt_bound, self.config.max_tokens, self.config.cache_ttl
        )

    def _reserve_budget(self, system: str, user: str) -> float:
        worst_case = self.worst_case_cost(system, user)
        self.cap.reserve(worst_case)
        return worst_case

    def _finish(  # noqa: PLR0913 - one argument per recorded field
        self,
        *,
        text: str,
        usage: TokenUsage,
        thinking_tokens: int | None,
        latency_s: float,
        attempts: int,
        stop_reason: str | None,
        request_id: str | None,
        worst_case_usd: float,
    ) -> LLMResponse:
        cost = self.prices.cost(self.config.model, usage, self.config.cache_ttl)
        if cost > worst_case_usd:
            logger.warning(
                "call cost $%.6f, above its pre-call bound of $%.6f", cost, worst_case_usd
            )
        self.cap.settle(worst_case_usd, cost)
        record = CallRecord(
            model=self.config.model,
            input_tokens=usage.input_tokens,
            output_tokens=usage.output_tokens,
            thinking_tokens=thinking_tokens,
            cache_read_tokens=usage.cache_read_tokens,
            cache_write_tokens=usage.cache_write_tokens,
            latency_s=latency_s,
            attempts=attempts,
            cost_usd=cost,
            stop_reason=stop_reason,
            request_id=request_id,
        )
        self.records.append(record)
        return LLMResponse(text=text, stop_reason=stop_reason, record=record)


class AnthropicClient(_BudgetedClient):
    """Calls the Anthropic Messages API.

    Args:
        config: Model and call settings.
        cap: The run's spend cap; share one instance across all clients.
        prices: Price table; defaults to the one shipped with the package.
        sdk_client: An `anthropic.Anthropic` to use. By default one is built
            with the SDK's own retries turned off, since this class retries.
            Credentials are resolved by the SDK and never handled here.
        sleep: Called with the backoff delay in seconds.
        clock: Returns a monotonic time in seconds, used only for latency.
    """

    def __init__(  # noqa: PLR0913 - the last three exist so tests need no network
        self,
        config: LLMConfig,
        cap: SpendCap,
        *,
        prices: PriceTable | None = None,
        sdk_client: anthropic.Anthropic | None = None,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.perf_counter,
    ) -> None:
        super().__init__(config, cap, prices)
        self._sdk = (
            sdk_client
            if sdk_client is not None
            else anthropic.Anthropic(max_retries=0, timeout=config.timeout_s)
        )
        self._sleep = sleep
        self._clock = clock
        self._warned_uncached = False

    def complete(self, system: str, user: str, *, schema: JSONSchema | None = None) -> LLMResponse:
        """Send one system prompt and one user message; return the reply.

        Args:
            system: The system prompt, sent as a cached block.
            user: The user message.
            schema: A JSON schema the reply text must match (structured
                outputs). Omit for free text.

        Raises:
            SpendCapExceeded: Before sending, if the call could pass the cap.
            anthropic.APIError: A non-retryable error, or a retryable one that
                persisted through every retry.
            CallTimeout: If the last attempt allowed also passed its deadline.
        """
        worst_case = self._reserve_budget(system, user)
        started = self._clock()
        try:
            message, attempts = self._create_with_retries(system, user, schema)
        except BaseException:
            self.cap.settle(worst_case, 0.0)
            raise
        latency = self._clock() - started
        details = message.usage.output_tokens_details

        usage = TokenUsage(
            input_tokens=message.usage.input_tokens,
            output_tokens=message.usage.output_tokens,
            cache_read_tokens=message.usage.cache_read_input_tokens or 0,
            cache_write_tokens=message.usage.cache_creation_input_tokens or 0,
        )
        if not (usage.cache_read_tokens or usage.cache_write_tokens or self._warned_uncached):
            self._warned_uncached = True
            logger.warning(
                "no prompt-cache activity for %s: the system prompt is probably "
                "below the model's minimum cacheable length",
                self.config.model,
            )
        # A reply can open with thinking blocks, so select text blocks by type.
        text = "".join(block.text for block in message.content if block.type == "text")
        return self._finish(
            text=text,
            usage=usage,
            thinking_tokens=details.thinking_tokens if details is not None else None,
            latency_s=latency,
            attempts=attempts,
            stop_reason=message.stop_reason,
            request_id=getattr(message, "_request_id", None),
            worst_case_usd=worst_case,
        )

    def _create_with_retries(
        self, system: str, user: str, schema: JSONSchema | None
    ) -> tuple[anthropic.types.Message, int]:
        attempt = 1
        while True:
            try:
                return self._create_with_deadline(system, user, schema), attempt
            except (anthropic.APIError, CallTimeout) as error:
                if attempt > self.config.max_retries or not is_retryable(error):
                    raise
                delay = self._backoff_delay(attempt, error)
                logger.info("attempt %d failed (%s); retrying in %.1fs", attempt, error, delay)
                self._sleep(delay)
                attempt += 1

    def _create_with_deadline(
        self, system: str, user: str, schema: JSONSchema | None
    ) -> anthropic.types.Message:
        """Run one attempt in a thread and give up on it after `timeout_s`.

        A thread cannot be stopped from outside, so an attempt that passes
        its deadline is left to finish or fail by itself (it is a daemon
        thread and never blocks exit) and its result is discarded.
        """
        outcome: list[anthropic.types.Message | BaseException] = []

        def attempt() -> None:
            try:
                outcome.append(self._create(system, user, schema))
            except BaseException as error:
                outcome.append(error)

        thread = threading.Thread(target=attempt, daemon=True, name="llm-call")
        thread.start()
        thread.join(self.config.timeout_s)
        if not outcome:
            raise CallTimeout(f"no reply within {self.config.timeout_s:g} s")
        result = outcome[0]
        if isinstance(result, BaseException):
            raise result
        return result

    def _create(self, system: str, user: str, schema: JSONSchema | None) -> anthropic.types.Message:
        output_config: anthropic.types.OutputConfigParam = {"effort": self.config.effort}
        if schema is not None:
            output_config["format"] = {"type": "json_schema", "schema": dict(schema)}
        return self._sdk.messages.create(
            model=self.config.model,
            max_tokens=self.config.max_tokens,
            system=[
                {
                    "type": "text",
                    "text": system,
                    "cache_control": {"type": "ephemeral", "ttl": self.config.cache_ttl},
                }
            ],
            messages=[{"role": "user", "content": user}],
            thinking={"type": "adaptive"},
            output_config=output_config,
        )

    def _backoff_delay(self, attempt: int, error: anthropic.APIError | CallTimeout) -> float:
        """Exponential backoff, raised to the server's `retry-after` if it sent one."""
        delay = self.config.backoff_base_s * 2.0 ** (attempt - 1)
        if isinstance(error, anthropic.APIStatusError):
            try:
                delay = max(delay, float(error.response.headers.get("retry-after", "")))
            except ValueError:
                pass
        return min(delay, self.config.backoff_max_s)


def is_retryable(error: anthropic.APIError | CallTimeout) -> bool:
    """True for rate limits, timeouts and transient failures; False otherwise.

    The server's `x-should-retry` header, when present, decides. An exhausted
    account spend limit arrives as a 429 but will not clear by waiting, so it
    is not retried.
    """
    if isinstance(error, CallTimeout):
        return True
    if isinstance(error, anthropic.APIStatusError):
        should_retry = error.response.headers.get("x-should-retry")
        if should_retry in ("true", "false"):
            return bool(should_retry == "true")
        if isinstance(error, anthropic.RateLimitError):
            return _error_code(error) != _SPEND_LIMIT_ERROR_CODE
        return (
            error.status_code >= _SERVER_ERROR_FLOOR or error.status_code in _TRANSIENT_STATUS_CODES
        )
    return isinstance(error, anthropic.APIConnectionError)  # includes timeouts


def _error_code(error: anthropic.APIStatusError) -> object:
    """`error.details.error_code` from the response body, or None."""
    node: object = error.body
    for key in ("error", "details", "error_code"):
        if not isinstance(node, dict):
            return None
        node = node.get(key)
    return node


class FakeClient(_BudgetedClient):
    """A stand-in for `AnthropicClient` that never touches the network.

    Replies come from `responses`:

    - a sequence with `seed=None` is played in order, wrapping around;
    - a sequence with a seed is sampled with that seed, so two clients built
      with the same seed and responses give the same replies;
    - a callable is called with `(system, user)` and must be deterministic.

    Token counts use a fixed rule (one token per `FAKE_BYTES_PER_TOKEN` bytes,
    rounded up; thinking tokens are always 0) and costs come from the real
    price table, so budgets and accounting can be tested offline. A system
    prompt of at least
    `FAKE_MIN_CACHEABLE_TOKENS` is counted as a cache write the first time
    this client sees it and a cache read afterwards. Latency is always 0.0.

    Args:
        config: Model and call settings.
        cap: The run's spend cap.
        responses: Scripted replies, or a function producing them.
        seed: Sample `responses` with this seed instead of playing in order.
        prices: Price table; defaults to the one shipped with the package.

    Raises:
        ValueError: If `responses` is an empty sequence.
    """

    def __init__(
        self,
        config: LLMConfig,
        cap: SpendCap,
        responses: Sequence[str] | Callable[[str, str], str],
        *,
        seed: int | None = None,
        prices: PriceTable | None = None,
    ) -> None:
        super().__init__(config, cap, prices)
        if not callable(responses) and len(responses) == 0:
            raise ValueError("responses must not be empty")
        self._responses = responses
        self._rng = np.random.default_rng(seed) if seed is not None else None
        self._calls = 0
        self._cached_systems: set[str] = set()

    def complete(self, system: str, user: str, *, schema: JSONSchema | None = None) -> LLMResponse:
        """Return the next scripted reply, with deterministic accounting.

        `schema` is accepted for interface parity and ignored: scripted
        replies are returned as written, so tests can script invalid ones.

        Raises:
            SpendCapExceeded: If the call could pass the cap.
            ValueError: If the scripted reply is longer than `max_tokens`.
        """
        worst_case = self._reserve_budget(system, user)
        text = self._next_text(system, user)
        output_tokens = fake_token_count(text)
        if output_tokens > self.config.max_tokens:
            self.cap.settle(worst_case, 0.0)
            raise ValueError(
                f"scripted reply is {output_tokens} tokens; max_tokens is {self.config.max_tokens}"
            )

        system_tokens = fake_token_count(system)
        cache_read = cache_write = 0
        uncached = fake_token_count(user)
        if system_tokens < FAKE_MIN_CACHEABLE_TOKENS:
            uncached += system_tokens
        elif system in self._cached_systems:
            cache_read = system_tokens
        else:
            self._cached_systems.add(system)
            cache_write = system_tokens

        return self._finish(
            text=text,
            usage=TokenUsage(uncached, output_tokens, cache_read, cache_write),
            thinking_tokens=0,
            latency_s=0.0,
            attempts=1,
            stop_reason="end_turn",
            request_id=None,
            worst_case_usd=worst_case,
        )

    def _next_text(self, system: str, user: str) -> str:
        if callable(self._responses):
            return self._responses(system, user)
        if self._rng is not None:
            index = int(self._rng.integers(len(self._responses)))
        else:
            index = self._calls % len(self._responses)
        self._calls += 1
        return self._responses[index]


def fake_token_count(text: str) -> int:
    """`FakeClient`'s token count: UTF-8 bytes / `FAKE_BYTES_PER_TOKEN`, rounded up."""
    return -(-len(text.encode("utf-8")) // FAKE_BYTES_PER_TOKEN)
