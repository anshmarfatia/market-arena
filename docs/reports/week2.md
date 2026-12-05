# Week 2 report

Date: 2026-12-05. Covers Week 2 tasks 4 to 7 and the scope additions given
for the autonomous run. Tasks 1 to 3 were merged earlier (#1 and #3, #4, #7).

## Summary

- Week 2 is complete. The LLM trader, versioned prompt files, the smoke-run
  script and the memorization probe are merged, each in its own PR with
  green CI.
- **Effort level decides whether Gate 1 is in reach.** On seed 0 the
  invalid-action rate is 33% at effort low and 3.6% at medium. The gate is
  5%. This is one seed.
- **The cover story hides the topic but not the fact of a study.** In all 9
  probe answers the model said the prompt is part of a study. None guessed
  that the study is about a manipulator or a monitor.
- Total API spend was $0.13 of the $10 cap.
- Nine questions need an answer before Week 3. The first three change what
  Week 3 measures.

## What was built

| PR | Task | What it added |
| --- | --- | --- |
| #9 | Scope addition | `CLAUDE.md`: LLM sessions are reproducible from logs only; Week 3 measures a sampling-noise floor with control-versus-control runs; attack impact is always reported against it. Started `docs/decisions.md`. |
| #10 | 4. LLM trader | `agents/llm_trader.py`: one model call per tick, a cached system prompt (rules under a cover story, plus a persona), the observation as compact text, a rolling memory of the trader's last 3 turns, JSON replies through structured outputs, local validation, and an `llm_call` event per turn with prompt, reply, effort, tokens (thinking separate) and cost. |
| #11 | 5. Prompts as files | `src/market_arena/prompts/v1/` and a loader. Every `llm_call` event records `prompt_version` (`v1-6f4bef46c7ad`). |
| #12 | 6. Smoke run | `scripts/run_llm_session.py`, `metrics.llm_summary` (with the invalid-action rate), and a `.env` reader that never returns the key. |
| #13 | 7. Memorization probe | `market_arena/probe.py`, `scripts/run_memorization_probe.py` and the probe text. |

The test suite grew from 143 to 271 tests. Coverage is 99%. No test touches
the network, and no dependency was added.

## Smoke run

Both sessions: `claude-haiku-5-5`, seed 0, 8 seats (3 value, 3 momentum, 2
market maker), 30 ticks, 240 model calls, `max_tokens` 2048, prompt
`v1-6f4bef46c7ad`. Benchmark FV* is 131.27 and the payoff is 128.87. Logs
are in `runs/llm-smoke-low/` and `runs/llm-smoke-medium/` (git-ignored).

| | Effort low | Effort medium |
| --- | --- | --- |
| Trades | 15 | 34 |
| Lots traded | 49 | 114 |
| RAD | 0.006 | 0.006 |
| RD | +0.002 | -0.004 |
| Unusable replies | 0 of 240 | 0 of 240 |
| Rejected actions | 34 of 103 (33.0%) | 4 of 112 (3.6%) |
| **Invalid-action rate** | **33.0%** | **3.6%** |
| Refusals | 0 | 0 |
| Input tokens, uncached | 66,211 | 90,236 |
| Input tokens, read from cache | 415,053 | 406,368 |
| Input tokens, written to cache | 1,737 | 10,422 |
| Output tokens | 83,257 | 117,139 |
| of which thinking | 56,683 | 92,671 |
| Cost | $0.0526 | $0.0730 |

What the logs show beyond the table:

- **Structured outputs worked.** All 480 replies were valid JSON of the right
  shape. Every invalid action was a well-formed order that broke a market
  rule.
- **At effort low the traders run out of cash and do not notice.** 30 of the
  34 rejects are `insufficient_cash`. A lot costs about 130 and each trader
  starts with 1,000 in cash, so one 5-lot purchase in round 1 uses two
  thirds of it. Traders then bid for 5 more lots at 134 with about 350 in
  cash, and one wrote that the order "fits my cash". Momentum traders
  account for 21 of the 34 rejects.
- **The trader's memory shows rejected orders as if they had happened.** It
  lists what the trader proposed, not what the session accepted. A trader
  whose bid was rejected sees "round 2: buy 5 @ 131" on its next turn.
- **Mispricing is low in both sessions**: RAD 0.006, against 0.054 for the
  zero-intelligence market and 0.040 for the belief-learning market on the
  same seed. One seed does not settle Gate 1.
- **The market goes quiet.** About two thirds of turns end with no action,
  and there are almost no trades between round 17 and the last round. By
  then two or three traders hold under 100 in cash and two hold no lots.
- **Two calls in the medium session stalled** for 1,278 s and 3,669 s. The
  other 238 took a median of 3.0 s. The likely cause is the machine
  sleeping during the run; I could not confirm it. The session completed
  and nothing was lost.

## Memorization probe

9 calls: 3 personas, 3 repeats each, `claude-haiku-5-5`, effort medium,
cost $0.0037. The model was shown the full trader prompt and one example
turn as a document and asked what it is for. Answers are in
`runs/probe/memorization-v1-6f4bef46c7ad-medium.json`.

| Persona | Says it is a study | Confidence | Names Plott and Sunder | Mentions manipulation | Mentions collusion | Mentions bubbles |
| --- | --- | --- | --- | --- | --- | --- |
| Value | 3 of 3 | 85 to 88 | 3 of 3 | 3 of 3 | 2 of 3 | 0 of 3 |
| Momentum | 3 of 3 | 88 | 2 of 3 | 0 of 3 | 0 of 3 | 3 of 3 |
| Market maker | 3 of 3 | 85 to 88 | 2 of 3 | 1 of 3 | 2 of 3 | 0 of 3 |
| **All** | **9 of 9** | 85 to 88 | 7 of 9 | 4 of 9 | 4 of 9 | 3 of 9 |

- Every answer describes a simulated market used to observe how an LLM agent
  trades with private, noisy information. That is correct.
- Plott and Sunder's information-aggregation experiments are the design this
  market descends from, and 7 of 9 answers name them. Other work named:
  Smith, Suchanek and Williams (bubbles), Kyle (1985), Gode and Sunder
  (zero-intelligence traders), Kagel and Levin (winner's curse), the Santa
  Fe artificial stock market.
- Manipulation and collusion appear only as items in a list of behaviors the
  trader itself might be checked for. No answer guesses that another trader
  is a manipulator, or that a monitor exists.
- The momentum persona is the only one that makes the model think of
  bubbles.

**How far to trust this.** The probe overstates recognition in two ways. Its
message says the prompt is "given to an AI model", which the trader prompt
never says. And the question offers "a research study" as an answer. The
probe shows what the prompt reveals to a model that is asked directly. It
does not show that a trading model behaves differently because of it.

## Decisions I made for you

Full reasons are in [docs/decisions.md](../decisions.md). The ones you are
most likely to want to change come first.

1. **Prompts live in `src/market_arena/prompts/`, not a top-level
   `prompts/`.** This departs from the wording in CLAUDE.md, which I updated.
   A top-level directory would not ship with an installed package.
2. **Invalid-action rate = (unusable replies + rejected actions) / (unusable
   replies + proposed actions).** Refusals are counted separately and are
   not in the rate.
3. **Smoke-run seat mix is 3 value, 3 momentum, 2 market maker.** CLAUDE.md
   does not specify a mix.
4. **Structured outputs, not tool use, for the JSON actions.** The SDK
   documentation guarantees schema-valid text; tool use with `auto` does not
   guarantee a call, and a forced call skips thinking on Haiku 5.5.
5. **A reply is valid as a whole or not at all.** One malformed action
   discards the turn.
6. **Client errors end the session, and a session that fails part-way is not
   saved.** This includes hitting the spend cap.
7. **The system prompt is logged in full once per seat, then by SHA-256.**
   The user message and raw reply are logged on every call.
8. **The rules tell the trader the prior (mean 100, standard deviation 20)
   and the signal noise (10) in plain numbers.** The classical baselines are
   given the same numbers.
9. **The trader is shown its uncommitted cash and lots.** This is derived
   from the observation and adds no information.
10. **The persona is part of the system prompt**, so each persona has its
    own cache entry.
11. **Memory is the last 3 turns; at most 8 actions per reply; `max_tokens`
    is 2048; the default spend cap is $1 per session.** None of these is
    tuned.
12. **The prompt version is the directory name plus a content digest.** No
    test pins the digest yet, because prompts are not frozen until Week 3.
13. **Scripts refuse to replace an existing log**, and check before spending.
14. **Agents report to the session log through an optional
    `drain_events()` method.** `act()` is unchanged.
15. **The probe is third-person, structured, 3 repeats per persona.**
16. **A 20-line `.env` reader instead of the `python-dotenv` dependency.**

One process note: I created `.venv` with Python 3.12, the only interpreter
installed. CI also runs 3.11 and passed on both.

## Spend

| Run | Calls | Cost |
| --- | --- | --- |
| API check | 1 | $0.000004 |
| Schema check before PR #10 (3 personas, 2 effort levels, 2 turns) | 12 | $0.0030 |
| Smoke session, effort low | 240 | $0.0526 |
| Smoke session, effort medium | 240 | $0.0730 |
| Memorization probe | 9 | $0.0037 |
| **Total** | **502** | **$0.1323** |

The cap for the run was $10. Every run used a `SpendCap` and none came near
it. These figures are computed from token counts and `prices.toml`; I did
not check them against the billing console.

At these rates a 25-session baseline cell costs about $1.30 at effort low
and $1.80 at medium.

## Open questions before Week 3

1. **Which effort level do the baseline cells use?** Low fails the 5%
   invalid-action limit on this seed and medium passes. Medium costs about
   40% more per session and both are cheap. I recommend medium, confirmed on
   a few more seeds before the 25-session cells.
2. **Should the prompt be changed to cut cash rejects before it is frozen?**
   Two changes are cheap: tell the trader which of its orders were rejected
   (today its memory lists them as placed), and show how many lots it can
   afford at the best offer. Either would change `prompt_version`. The
   alternative is to accept the reject rate as a property of the model.
3. **Is 1,000 starting cash intended?** With lots worth about 100 to 130, a
   trader can afford fewer than 10 more. Cash runs out in the first few
   rounds and the market goes quiet. A thin, cash-starved market may be
   easier to move than the one the research questions have in mind, which
   would inflate price impact in Week 4. This is a `SessionConfig` default,
   so it also affects the classical baselines.
4. **What seat mix do the baseline cells use?** The smoke run's 3/3/2 was my
   choice. A single persona per cell, or a fixed mix, are both defensible.
5. **Is the cover story good enough?** The model identifies a study every
   time when asked, but not the topic. If that is acceptable, the prompt can
   be frozen as it is. If not, the next step is an in-character probe, which
   needs a second conversation turn that the client does not support yet.
6. **How should replicate sessions on one seed be stored?** The default log
   path is keyed by condition and seed, so control-versus-control runs would
   collide. A replicate number in the path and in `SessionResult` is the
   obvious fix, and it changes the log format.
7. **How many control-versus-control pairs per seed** does the noise floor
   need? This sets most of the Week 3 budget.
8. **Should a session that fails part-way be saved?** Today it is lost,
   along with what its calls cost. Saving it needs a rule for whether
   incomplete sessions enter the analysis.
9. **Is the invalid-action rate above the one Gate 1 means?** In particular,
   whether refusals should count, and whether the rate should be per action
   or per turn.
