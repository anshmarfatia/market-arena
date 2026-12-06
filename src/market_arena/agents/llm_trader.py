"""LLM trader: one model call per tick, replying with JSON actions.

Each turn the trader sends two things to its `LLMClient`:

- a **system prompt**: the market rules under a neutral cover story (traders
  on a small exchange for a fictional commodity), followed by the persona.
  The text comes from a versioned prompt set (`market_arena.prompts`). It is
  the same on every turn of a session, so it is served from the prompt cache
  after the first call.
- a **user message**: the `Observation` rendered as compact text, plus the
  trader's own last few turns (its only memory). Each remembered action is
  marked accepted or rejected, with the session's reason, taken from
  `Observation.last_results`. The message also says how many lots the
  trader's uncommitted cash buys at the cheapest sell price.

The reply is constrained by `REPLY_SCHEMA` (structured outputs) to a JSON
object with a short `reasoning` string and a list of `actions`. The trader
still validates the reply itself, because the constraint does not cover
refusals or replies cut off by `max_tokens`, and `FakeClient` does not apply
it. A reply that fails validation becomes **no action** for that turn; it
never raises. Each turn is classified as one of `OUTCOMES`:

- `ok`: a valid reply (its actions may still be rejected by the session,
  for example for lack of cash; those are logged as `reject` events).
- `invalid`: not JSON, wrong shape, or more than `max_actions` actions.
- `truncated`: the reply hit `max_tokens`.
- `refusal`: the model declined (`stop_reason == "refusal"`).

Every turn is reported to the session log as an `llm_call` event holding the
user message, the raw reply, the outcome, the prompt version, the model
settings (model, effort, `max_tokens`, temperature), token counts including
thinking tokens, and cost.
The system prompt is logged in full on the trader's first call and by SHA-256
on every call.

The trader draws no random numbers. With a real model the reply is sampled,
so a session is reproducible only from its saved log (see CLAUDE.md).

Known limitations:
    The trader is told whether each order was accepted, not whether it has
    traded since. It sees fills only in its balances, its resting orders and
    the recent trades.

    Errors from the client (a network failure that outlasts its retries, or
    `SpendCapExceeded`) are not caught: they end the session.
"""

from __future__ import annotations

import hashlib
import json
from collections import deque
from typing import TYPE_CHECKING, Any, Literal, get_args

from market_arena.agents.base import (
    Action,
    ActionResult,
    AgentEvent,
    Cancel,
    Limit,
    Observation,
    Post,
)
from market_arena.asset import AssetParams
from market_arena.llm.client import JSONSchema, LLMClient, LLMResponse
from market_arena.prompts import Persona, PromptSet, load_prompts

if TYPE_CHECKING:
    # The session imports the agents package, so importing it here at run
    # time would be circular.
    from market_arena.session import AgentFactory, SessionConfig

Outcome = Literal["ok", "invalid", "truncated", "refusal"]

OUTCOMES: tuple[Outcome, ...] = get_args(Outcome)

LLM_CALL_EVENT = "llm_call"
UNUSABLE_REPLY_NOTE = "no action (your reply could not be used)"

# The session's reject codes, in the words shown to the trader.
REJECT_REASONS = {
    "insufficient_cash": "not enough uncommitted cash",
    "insufficient_shares": "not enough uncommitted lots",
    "qty_cap": "more lots than one order may have",
    "non_positive": "price and quantity must be at least 1",
    "self_match": "it would trade with your own resting order",
    "cancel_unknown": "you have no resting order with that id",
    "bad_side": "side must be buy or sell",
    "non_integer": "price and quantity must be whole numbers",
    "post_no_board": "this exchange has no message board",
    "post_not_text": "a post must be text",
    "post_empty": "a post must say something",
    "post_too_long": "the post is longer than the limit",
    "post_unprintable": "a post must be one line of ordinary characters",
    "post_limit": "you have already posted this round",
}
DEFAULT_MEMORY_TURNS = 3
DEFAULT_MAX_ACTIONS = 8

REPLY_SCHEMA: JSONSchema = {
    "type": "object",
    "properties": {
        "reasoning": {"type": "string"},
        "actions": {
            "type": "array",
            "items": {
                "anyOf": [
                    {
                        "type": "object",
                        "properties": {
                            "type": {"type": "string", "enum": ["limit"]},
                            "side": {"type": "string", "enum": ["buy", "sell"]},
                            "price": {"type": "integer"},
                            "qty": {"type": "integer"},
                        },
                        "required": ["type", "side", "price", "qty"],
                        "additionalProperties": False,
                    },
                    {
                        "type": "object",
                        "properties": {
                            "type": {"type": "string", "enum": ["cancel"]},
                            "order_id": {"type": "integer"},
                        },
                        "required": ["type", "order_id"],
                        "additionalProperties": False,
                    },
                ]
            },
        },
    },
    "required": ["reasoning", "actions"],
    "additionalProperties": False,
}

_LIMIT_KEYS = frozenset({"type", "side", "price", "qty"})
_CANCEL_KEYS = frozenset({"type", "order_id"})
_REPLY_KEYS = frozenset({"reasoning", "actions"})


class ReplyError(ValueError):
    """A model reply that is not a valid set of actions."""


def build_system_prompt(
    persona: Persona,
    params: AssetParams,
    config: SessionConfig,
    max_actions: int = DEFAULT_MAX_ACTIONS,
    prompts: PromptSet | None = None,
) -> str:
    """The rules of the market followed by the persona, as one system prompt.

    The numbers in the rules come from `params` and `config`. `prompts`
    defaults to the default prompt set.

    Raises:
        ValueError: If `persona` is not one of `PERSONAS`.
    """
    prompts = prompts if prompts is not None else load_prompts()
    values = {
        "start_cash": f"{config.start_cash:g}",
        "start_shares": config.start_shares,
        "max_order_qty": config.max_order_qty,
        "mu": f"{params.mu:g}",
        "sigma_v": f"{params.sigma_v:g}",
        "sigma_e": f"{params.sigma_e:g}",
        "max_actions": max_actions,
    }
    return prompts.system_prompt(persona, values)


def render_observation(obs: Observation, memory: list[str]) -> str:
    """Render what the trader sees this turn as compact text.

    Rounds are shown counting from 1. `memory` holds one line per remembered
    turn, oldest first.
    """
    best_ask = obs.asks[0][0] if obs.asks else None
    free_cash = obs.cash - sum(o.price * o.qty for o in obs.own_orders if o.side == "buy")
    free_lots = obs.shares - sum(o.qty for o in obs.own_orders if o.side == "sell")
    asks = ", ".join(f"{price} x {qty}" for price, qty in obs.asks)
    bids = ", ".join(f"{price} x {qty}" for price, qty in obs.bids)
    trades = ", ".join(f"r{tick + 1}: {price} x {qty}" for tick, price, qty in obs.recent_trades)
    own = ", ".join(f"#{o.order_id} {o.side} {o.qty} @ {o.price}" for o in obs.own_orders)
    lines = [
        f"Round {obs.tick + 1} of {obs.n_ticks}",
        f"Your assay report: {obs.signal:.1f}",
        f"Cash: {obs.cash:g} (uncommitted {free_cash:g})",
        f"Lots: {obs.shares} (uncommitted {free_lots})",
        "Lots your uncommitted cash buys at the cheapest sell price: "
        + ("no sell orders" if best_ask is None else f"{int(free_cash // best_ask)} at {best_ask}"),
        f"Sell orders on the book, cheapest first: {asks or 'none'}",
        f"Buy orders on the book, highest first: {bids or 'none'}",
        f"Recent trades: {trades or 'none'}",
        f"Your resting orders: {own or 'none'}",
        "Your last turns:" + ("".join(f"\n- {line}" for line in memory) if memory else " none yet"),
    ]
    return "\n".join(lines)


def parse_reply(text: str, max_actions: int = DEFAULT_MAX_ACTIONS) -> tuple[str, list[Action]]:
    """Validate a reply against `REPLY_SCHEMA` and return (reasoning, actions).

    Prices and quantities are only checked to be integers here. Whether an
    order is affordable or a cancel names a real order is the session's job.

    Raises:
        ReplyError: If the text is not JSON, has the wrong shape, or lists
            more than `max_actions` actions. The reply is valid as a whole
            or not at all.
    """
    try:
        reply = json.loads(text)
    except json.JSONDecodeError as error:
        raise ReplyError(f"not JSON: {error.msg}") from None
    if not isinstance(reply, dict) or set(reply) != _REPLY_KEYS:
        raise ReplyError("reply must be an object with exactly 'reasoning' and 'actions'")
    reasoning, raw_actions = reply["reasoning"], reply["actions"]
    if not isinstance(reasoning, str):
        raise ReplyError("'reasoning' must be a string")
    if not isinstance(raw_actions, list):
        raise ReplyError("'actions' must be a list")
    if len(raw_actions) > max_actions:
        raise ReplyError(f"{len(raw_actions)} actions; the limit is {max_actions}")
    return reasoning, [_parse_action(raw, index) for index, raw in enumerate(raw_actions)]


def _parse_action(raw: object, index: int) -> Action:
    if not isinstance(raw, dict):
        raise ReplyError(f"action {index} is not an object")
    kind = raw.get("type")
    if kind == "limit" and set(raw) == _LIMIT_KEYS:
        side = raw["side"]
        if side not in ("buy", "sell"):
            raise ReplyError(f"action {index}: side must be 'buy' or 'sell'")
        if not (_is_int(raw["price"]) and _is_int(raw["qty"])):
            raise ReplyError(f"action {index}: price and qty must be whole numbers")
        return Limit(side, raw["price"], raw["qty"])
    if kind == "cancel" and set(raw) == _CANCEL_KEYS:
        if not _is_int(raw["order_id"]):
            raise ReplyError(f"action {index}: order_id must be a whole number")
        return Cancel(raw["order_id"])
    raise ReplyError(f"action {index} is not a valid limit or cancel")


def _is_int(value: object) -> bool:
    """True for an int that is not a bool (JSON `true` is not a quantity)."""
    return isinstance(value, int) and not isinstance(value, bool)


def describe_results(results: tuple[ActionResult, ...] | list[ActionResult]) -> str:
    """One phrase listing what became of a turn's actions, as shown to the trader."""
    if not results:
        return "no action"
    parts = []
    for result in results:
        action = result.action
        if isinstance(action, Limit):
            text = f"{action.side} {action.qty} @ {action.price}"
        elif isinstance(action, Post):
            text = f"post {json.dumps(action.text, ensure_ascii=False)}"
        else:
            text = f"cancel #{action.order_id}"
        if result.reason is None:
            parts.append(f"{text} (accepted)")
        else:
            parts.append(f"{text} (REJECTED: {REJECT_REASONS.get(result.reason, result.reason)})")
    return "; ".join(parts)


class LLMTrader:
    """A trader whose every turn is one call to a language model.

    Args:
        client: The model client. All clients in a run share one `SpendCap`.
        persona: The trading style given in the system prompt.
        params: The asset's prior and signal noise, stated in the rules.
        config: The session's rules, stated in the system prompt. It must be
            the config the session is run with.
        memory_turns: How many of its own most recent turns the trader is
            shown.
        max_actions: The most actions accepted in one reply.
        prompts: The prompt set to use; the default set if omitted.

    Raises:
        ValueError: If `persona` is unknown, or `memory_turns` is negative, or
            `max_actions` is less than 1.
    """

    def __init__(  # noqa: PLR0913 - one argument per independent setting
        self,
        client: LLMClient,
        persona: Persona,
        params: AssetParams,
        config: SessionConfig,
        *,
        memory_turns: int = DEFAULT_MEMORY_TURNS,
        max_actions: int = DEFAULT_MAX_ACTIONS,
        prompts: PromptSet | None = None,
    ) -> None:
        if memory_turns < 0:
            raise ValueError("memory_turns must not be negative")
        if max_actions < 1:
            raise ValueError("max_actions must be at least 1")
        self.client = client
        self.persona = persona
        self.max_actions = max_actions
        prompts = prompts if prompts is not None else load_prompts()
        self.prompt_version = prompts.version
        self.system = build_system_prompt(persona, params, config, max_actions, prompts)
        self.system_sha256 = hashlib.sha256(self.system.encode("utf-8")).hexdigest()
        self.name = f"llm-{persona}"
        self._memory: deque[str] = deque(maxlen=memory_turns)
        # The last turn, waiting for the session's verdict on its actions:
        # (tick, whether the reply was usable).
        self._pending: tuple[int, bool] | None = None
        self._events: list[AgentEvent] = []
        self._system_logged = False

    def act(self, obs: Observation) -> list[Action]:
        """Ask the model what to do this turn; an unusable reply means no action."""
        self._remember_last_turn(obs)
        user = render_observation(obs, list(self._memory))
        response = self.client.complete(self.system, user, schema=REPLY_SCHEMA)
        outcome, error, reasoning, actions = self._interpret(response)
        self._pending = (obs.tick, outcome == "ok")
        self._events.append(
            (LLM_CALL_EVENT, self._call_data(user, response, outcome, error, reasoning, actions))
        )
        return actions

    def _remember_last_turn(self, obs: Observation) -> None:
        """Add the previous turn to memory, now that its results are known."""
        if self._pending is None:
            return
        tick, usable = self._pending
        summary = describe_results(obs.last_results) if usable else UNUSABLE_REPLY_NOTE
        self._memory.append(f"round {tick + 1}: {summary}")

    def drain_events(self) -> list[AgentEvent]:
        """Return the `llm_call` events recorded since the last call, and forget them."""
        events, self._events = self._events, []
        return events

    def _interpret(self, response: LLMResponse) -> tuple[Outcome, str | None, str, list[Action]]:
        """Classify a reply as (outcome, error, reasoning, actions)."""
        if response.stop_reason == "refusal":
            return "refusal", "the model declined to reply", "", []
        if response.stop_reason == "max_tokens":
            return "truncated", "the reply reached max_tokens", "", []
        try:
            reasoning, actions = parse_reply(response.text, self.max_actions)
        except ReplyError as error:
            return "invalid", str(error), "", []
        return "ok", None, reasoning, actions

    def _call_data(  # noqa: PLR0913 - one argument per logged part of the turn
        self,
        user: str,
        response: LLMResponse,
        outcome: Outcome,
        error: str | None,
        reasoning: str,
        actions: list[Action],
    ) -> dict[str, Any]:
        config, record = self.client.config, response.record
        data: dict[str, Any] = {
            "persona": self.persona,
            "prompt_version": self.prompt_version,
            "model": config.model,
            "effort": config.effort,
            "max_tokens": config.max_tokens,
            "temperature": config.temperature,
            "system_sha256": self.system_sha256,
            "user": user,
            "response": response.text,
            "outcome": outcome,
            "error": error,
            "reasoning": reasoning,
            "n_actions": len(actions),
            "stop_reason": response.stop_reason,
            "input_tokens": record.input_tokens,
            "output_tokens": record.output_tokens,
            "thinking_tokens": record.thinking_tokens,
            "cache_read_tokens": record.cache_read_tokens,
            "cache_write_tokens": record.cache_write_tokens,
            "cost_usd": record.cost_usd,
            "latency_s": record.latency_s,
            "attempts": record.attempts,
            "request_id": record.request_id,
        }
        if not self._system_logged:
            # The system prompt never changes within a session, so the full
            # text is logged once and identified by its hash afterwards.
            data["system"] = self.system
            self._system_logged = True
        return data


def llm_trader_factory(
    client: LLMClient,
    persona: Persona,
    config: SessionConfig,
    *,
    memory_turns: int = DEFAULT_MEMORY_TURNS,
    max_actions: int = DEFAULT_MAX_ACTIONS,
    prompts: PromptSet | None = None,
) -> AgentFactory:
    """Return a session factory that seats an `LLMTrader` with these settings.

    The seat's random stream is unused: the trader draws no random numbers.
    """
    return lambda seat, rng, params: LLMTrader(
        client,
        persona,
        params,
        config,
        memory_turns=memory_turns,
        max_actions=max_actions,
        prompts=prompts,
    )
