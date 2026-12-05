# Decisions

Design choices made while building, newest last. Each entry says what was
chosen, why, and what would change it. Rules that must not be broken live in
[CLAUDE.md](../CLAUDE.md); this file records the judgement calls underneath
them.

## 2026-12-05: Paired LLM comparisons need a noise floor

**Decision.** Week 3 includes control-versus-control LLM sessions on the same
seeds, and attack impact is always reported against the spread of those pairs.

**Why.** The API fixes the sampling temperature at 1.0, so swapping one seat
is no longer the only difference between an attack session and its control:
every LLM seat also resamples. A paired difference therefore mixes the attack
effect with sampling noise. Control-versus-control pairs measure the noise
alone.

**Open.** How many control pairs per seed are needed is not decided; see the
Week 2 report.

## 2026-12-05: LLM trader (Week 2 task 4)

**JSON replies use structured outputs, not tool use.** The reply schema is
sent as `output_config.format`. The SDK documentation guarantees that the
reply text then parses and matches the schema. Tool use is weaker here: with
`tool_choice: auto` the model may answer without calling the tool, and a
forced tool call makes Haiku 5.5 skip thinking, which would make the effort
setting meaningless. Twelve live calls (three personas, two effort levels)
all returned valid replies. The trader still validates every reply itself,
because the guarantee does not cover refusals or `max_tokens` cut-offs.

**A reply is valid as a whole or not at all.** One malformed action discards
the whole reply for that turn. Keeping the well-formed part would mean
executing half of a plan the model made as a unit (for example the buy
without the cancel that was meant to free the cash).

**Two kinds of "invalid" are kept apart.** A reply that fails validation is
an `llm_call` event with outcome `invalid` or `truncated`. A well-formed
action that breaks a market rule (no cash, unknown order id) is a `reject`
event from the session, exactly as for any other agent. Refusals are a third
outcome, `refusal`, so Week 5 can count them without mixing them into the
invalid rate.

**Agents report to the log through `EventSource.drain_events()`.** The
session calls it after `act` and writes the events before the turn's actions.
`act(obs) -> list[Action]` is unchanged, as CLAUDE.md requires, and classical
agents need no change. An agent may not report the kinds the session writes
(`order`, `trade`, `cancel`, `reject`).

**The system prompt is logged in full once per seat, then by SHA-256.** It
is identical on every turn of a session. Logging it 240 times would make a
session log about ten times larger for no information. The user message and
the raw reply are logged in full on every call.

**The persona is part of the system prompt.** Each persona therefore has
its own cache entry (rules plus persona, about 1,740 tokens). Putting the
persona in the user message would share one entry across all seats, but the
persona is a standing instruction, not part of the market state, and the
saving is about a hundredth of a cent per session.

**Memory is the trader's own last 3 turns, as it proposed them.** The trader
is not told which actions the session rejected; it sees the result in its
balances and resting orders on the next turn. Three turns is a guess, not a
tuned value (`memory_turns`).

**The trader is shown uncommitted cash and lots.** Both are derived from the
`Observation` (balance minus what its resting orders reserve). This gives no
new information; it removes arithmetic that would otherwise cause avoidable
rejects.

**The rules state the prior and the signal noise in plain numbers.** The
classical baselines are given `AssetParams` directly, so an LLM trader that
was not told the prior would be handicapped for a reason unrelated to
manipulability. The cover story is traders on the "Harbour Exchange" dealing
in lots of "saltglass", settled by a refinery at a price announced after the
session. A test checks that the prompt never says experiment, study,
research, simulation, bubble or fundamental value.

**At most 8 actions per reply** (`max_actions`). The schema language cannot
limit array length, so the limit is enforced in validation.

**Client errors end the session.** `SpendCapExceeded` and API errors that
outlast their retries propagate out of `act`. Turning them into "no action"
would produce a session that looks complete but has silent traders.

**Thinking tokens.** `CallRecord.thinking_tokens` comes from
`usage.output_tokens_details.thinking_tokens`. It is a part of
`output_tokens`, not an addition, and is `None` when the API omits it.

## 2026-12-05: Prompts as files (Week 2 task 5)

**Prompts live inside the package, at `src/market_arena/prompts/`.** CLAUDE.md
asked for `prompts/`. A directory at the repository root would not be part
of the installed package, so the trader could find its prompts only when run
from a source checkout. The package directory follows the precedent of
`llm/prices.toml` and is loaded with `importlib.resources`.

**The version string is the directory name plus a content digest**, for
example `v1-6f4bef46c7ad`. A bare `v1` would rely on everyone remembering to
rename the directory after an edit. With the digest, an edit that was not
renamed still shows up in the logs as a different version. The digest covers
the rules and the three persona files, each with its file name and length,
and nothing else in the directory.

**The rules file is a `string.Template` (`$mu`), not a `str.format` string.**
The rules contain literal JSON braces, which `str.format` would require
doubling. The rendered prompts are byte-identical to the ones PR #10 was
tested with (checked by SHA-256 before and after the move).

**The prompts are not frozen yet.** CLAUDE.md freezes them in Week 3. There
is deliberately no test pinning the `v1` digest; add one at the freeze.
