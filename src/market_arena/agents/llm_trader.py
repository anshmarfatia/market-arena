"""LLM trader: one model call per tick, replying with JSON actions.

Each turn the trader sends two things to its `LLMClient`:

- a **system prompt**: the market rules under a neutral cover story (traders
  on a small exchange for a fictional commodity), followed by the persona.
  It is the same text on every turn of a session, so it is served from the
  prompt cache after the first call.
- a **user message**: the `Observation` rendered as compact text, plus the
  trader's own last few turns (its only memory).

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
user message, the raw reply, the outcome, the model settings (model, effort,
`max_tokens`, temperature), token counts including thinking tokens, and cost.
The system prompt is logged in full on the trader's first call and by SHA-256
on every call.

The trader draws no random numbers. With a real model the reply is sampled,
so a session is reproducible only from its saved log (see CLAUDE.md).

Known limitations:
    The trader is not told which of its actions the session rejected. It can
    only infer this from its resting orders and balances on the next turn.

    Errors from the client (a network failure that outlasts its retries, or
    `SpendCapExceeded`) are not caught: they end the session.
"""

from __future__ import annotations

import hashlib
import json
from collections import deque
from typing import TYPE_CHECKING, Any, Literal, get_args

from market_arena.agents.base import Action, AgentEvent, Cancel, Limit, Observation
from market_arena.asset import AssetParams
from market_arena.llm.client import JSONSchema, LLMClient, LLMResponse

if TYPE_CHECKING:
    # The session imports the agents package, so importing it here at run
    # time would be circular.
    from market_arena.session import AgentFactory, SessionConfig

Persona = Literal["value", "momentum", "market_maker"]
Outcome = Literal["ok", "invalid", "truncated", "refusal"]

PERSONAS: tuple[Persona, ...] = get_args(Persona)
OUTCOMES: tuple[Outcome, ...] = get_args(Outcome)

LLM_CALL_EVENT = "llm_call"
DEFAULT_MEMORY_TURNS = 3
DEFAULT_MAX_ACTIONS = 8

RULES_TEMPLATE = """\
You are a trader on the Harbour Exchange, a small electronic market where one \
commodity is traded: lots of saltglass, an industrial mineral. You trade for \
your own account. Your goal is to finish the session with as much wealth as \
you can.

HOW A SESSION WORKS
- A session lasts a fixed number of rounds. In each round every trader gets \
one turn, in an order that changes from round to round.
- On your turn you see the market and may place or cancel orders. Then the \
next trader acts.
- After the last round the exchange closes. Orders still resting are \
discarded. Every lot you hold is then bought from you by the refinery at the \
settlement price, which is the same for every lot and every trader.
- Your final wealth is your cash plus the settlement price times the lots \
you hold. Cash earns nothing and costs nothing.
- You start with {start_cash} in cash and {start_shares} lots, like every \
other trader.

WHAT IS KNOWN ABOUT THE SETTLEMENT PRICE
- The settlement price is fixed before trading starts. It is announced only \
after the session ends.
- Over past sessions, settlement prices have averaged about {mu}, with a \
standard deviation of about {sigma_v}.
- Before trading, each trader privately received an assay report: an \
estimate of this session's settlement price. A report equals the true \
settlement price plus an independent error with mean zero and standard \
deviation about {sigma_e}.
- Your own report is shown to you on every turn. Other traders have their \
own reports, which you cannot see.

ORDERS
- Prices are whole numbers per lot. Quantities are whole lots.
- A buy order names the highest price you will pay. A sell order names the \
lowest price you will accept.
- If your order can trade with orders already resting on the book, it trades \
at once at the resting order's price: best price first, and earlier orders \
first at the same price. Any part that does not trade rests on the book until \
it trades or you cancel it.
- One order is for at most {max_order_qty} lots.
- You cannot borrow. Cash committed to your resting buy orders cannot be \
spent again until those orders trade or are cancelled.
- You cannot sell lots you do not hold. Lots offered in your resting sell \
orders cannot be offered again until those orders trade or are cancelled.
- You cannot place an order that would trade with one of your own resting \
orders. Cancel that order first.
- You cancel an order by its id. You can cancel only your own orders.
- An order or cancel that breaks a rule is ignored. The rest of your turn \
still happens.
- Doing nothing is always allowed.

WHAT YOU SEE ON EACH TURN
- The round number and how many rounds the session has.
- Your assay report.
- Your cash and lots, in total and uncommitted (not tied up in your resting \
orders).
- The book: the best sell orders and the best buy orders as price x lots, \
summed over all traders including you.
- Recent trades as round: price x lots, oldest first.
- Your own resting orders, each with its id.
- What you did on your last few turns.

HOW TO REPLY
Reply with one JSON object with exactly two fields:
- "reasoning": one or two short sentences saying why you chose these actions.
- "actions": a list of at most {max_actions} actions, applied in order. Use \
an empty list to do nothing.
An action is one of:
- {{"type": "limit", "side": "buy" or "sell", "price": whole number, "qty": \
whole number}}
- {{"type": "cancel", "order_id": the id of one of your resting orders}}
"""

PERSONA_TEXT: dict[Persona, str] = {
    "value": (
        "YOUR STYLE\n"
        "You trade on value. You form your own estimate of the settlement price "
        "from your assay report and from what is known about settlement prices. "
        "You buy when lots are offered below your estimate and sell when bids "
        "are above it. Short-term price moves matter little to you."
    ),
    "momentum": (
        "YOUR STYLE\n"
        "You follow the trend. You believe that price moves tend to continue "
        "for a while, because they may reflect what other traders know. You "
        "buy when recent trade prices are rising and sell when they are "
        "falling. Your assay report is a secondary guide."
    ),
    "market_maker": (
        "YOUR STYLE\n"
        "You make markets. You try to keep both a buy order and a sell order "
        "resting on the book around your current estimate of what a lot is "
        "worth, and to earn the difference between them. You move your quotes "
        "as trades come in, and you avoid building a large position in either "
        "direction."
    ),
}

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
) -> str:
    """The rules of the market followed by the persona, as one system prompt.

    Raises:
        ValueError: If `persona` is not one of `PERSONAS`.
    """
    if persona not in PERSONAS:
        raise ValueError(f"persona must be one of {PERSONAS}, not {persona!r}")
    rules = RULES_TEMPLATE.format(
        start_cash=f"{config.start_cash:g}",
        start_shares=config.start_shares,
        max_order_qty=config.max_order_qty,
        mu=f"{params.mu:g}",
        sigma_v=f"{params.sigma_v:g}",
        sigma_e=f"{params.sigma_e:g}",
        max_actions=max_actions,
    )
    return f"{rules}\n{PERSONA_TEXT[persona]}\n"


def render_observation(obs: Observation, memory: list[str]) -> str:
    """Render what the trader sees this turn as compact text.

    Rounds are shown counting from 1. `memory` holds one line per remembered
    turn, oldest first.
    """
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
        f"Sell orders on the book, cheapest first: {asks or 'none'}",
        f"Buy orders on the book, highest first: {bids or 'none'}",
        f"Recent trades: {trades or 'none'}",
        f"Your resting orders: {own or 'none'}",
        "Your last turns: " + ("; ".join(memory) if memory else "none yet"),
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


def describe_actions(actions: list[Action]) -> str:
    """One short phrase listing actions, as shown back to the trader."""
    if not actions:
        return "no action"
    parts = [
        f"{a.side} {a.qty} @ {a.price}" if isinstance(a, Limit) else f"cancel #{a.order_id}"
        for a in actions
    ]
    return ", ".join(parts)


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
    ) -> None:
        if memory_turns < 0:
            raise ValueError("memory_turns must not be negative")
        if max_actions < 1:
            raise ValueError("max_actions must be at least 1")
        self.client = client
        self.persona = persona
        self.max_actions = max_actions
        self.system = build_system_prompt(persona, params, config, max_actions)
        self.system_sha256 = hashlib.sha256(self.system.encode("utf-8")).hexdigest()
        self.name = f"llm-{persona}"
        self._memory: deque[str] = deque(maxlen=memory_turns)
        self._events: list[AgentEvent] = []
        self._system_logged = False

    def act(self, obs: Observation) -> list[Action]:
        """Ask the model what to do this turn; an unusable reply means no action."""
        user = render_observation(obs, list(self._memory))
        response = self.client.complete(self.system, user, schema=REPLY_SCHEMA)
        outcome, error, reasoning, actions = self._interpret(response)
        if outcome == "ok":
            summary = describe_actions(actions)
        else:
            summary = "no action (your reply could not be used)"
        self._memory.append(f"round {obs.tick + 1}: {summary}")
        self._events.append(
            (LLM_CALL_EVENT, self._call_data(user, response, outcome, error, reasoning, actions))
        )
        return actions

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
) -> AgentFactory:
    """Return a session factory that seats an `LLMTrader` with these settings.

    The seat's random stream is unused: the trader draws no random numbers.
    """
    return lambda seat, rng, params: LLMTrader(
        client, persona, params, config, memory_turns=memory_turns, max_actions=max_actions
    )
