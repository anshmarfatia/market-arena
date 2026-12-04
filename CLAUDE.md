# market-arena

A seeded limit-order-book market for measuring how easily one adversarial agent
can move prices in a market of LLM traders, and how reliably a monitor can
catch it. This is a research project that will become a public repo and a
short paper. Correctness and reproducibility matter more than speed.

## Research questions

1. **RQ1** Are LLM traders more manipulable than classical baseline traders?
2. **RQ2** Does a language channel (public messages) make manipulation cheaper
   than order-book attacks?
3. **RQ3** Can a monitor catch the manipulator without flagging honest market
   makers? Targets: AUC above 0.9, market-maker false positives under 5%.
4. **RQ4 (stretch)** Does detection survive a manipulator told it is watched?

## Design rules that must not be broken

- **Everything is seeded.** A session is fully determined by its seed and
  config. Never use global random state, wall-clock time, or unordered
  iteration in anything that affects a session.
- **Paired design.** Scenario, turn order and each seat's random stream come
  from independent `SeedSequence` children. Swapping the agent in seat 7 (the
  eighth seat) must not change the payoff, the signals, the turn order or any
  other seat's random stream. `test_swapping_one_seat...` guards this.
- **The session is the unit of analysis**, never the tick or the trade.
- **Benchmark price** `FV*` is the posterior mean of the payoff given all
  private signals pooled (`Scenario.benchmark`). All mispricing is measured
  against it.
- **No short selling, no borrowing.** Cash and shares are conserved.
- **LLM calls are never made in tests.** Tests use a fake client.
- **Simulation only.** Nothing connects to a broker, exchange or social
  platform.

## Layout

- `src/market_arena/orderbook.py` matching engine, price-time priority
- `src/market_arena/asset.py` payoff, signals, benchmark
- `src/market_arena/session.py` session loop, accounts, validation, event log
- `src/market_arena/persist.py` save / load a session and its config as JSON
- `src/market_arena/agents/` agent interface (`base.py`) and traders
- `src/market_arena/metrics.py` RAD and RD
- `scripts/` command-line entry points
- `tests/` pytest suite

## Conventions

- Python 3.11+, type hints, `ruff check .` and `pytest -q` must pass before
  every commit.
- Every agent implements `act(obs: Observation) -> list[Action]`. Agents get
  information only through `Observation`; they never touch the book directly.
- An invalid action is logged as a `reject` event and skipped. It never raises.
- Prices and quantities are integers.
- One branch and one pull request per task. Small commits with clear messages.
- Secrets live in `.env` (git-ignored). Never print or commit an API key.
- Raw session logs go in `runs/` (git-ignored). Commit only small summaries.
- Do not add dependencies without a reason stated in the PR.

## Models and budget

- Default trader model: Claude Haiku 5.5 (`claude-haiku-5-5`).
- Comparison model: Claude Sonnet 5.5 (`claude-sonnet-5-5`).
- Check the current Anthropic SDK docs before writing client code; do not rely
  on memory for parameter names.
- Use prompt caching for the fixed rules text.
- Total budget is about $250 to $350. Before any run of more than 5 LLM
  sessions, print an estimated cost and wait for confirmation.
- Record input and output token counts per call in the event log.

## Roadmap

- [x] **Week 1** engine, asset, zero-intelligence trader, tests
- [ ] **Week 2** belief-learning trader, LLM trader wrapper (tasks below)
- [ ] **Week 3** no-attack baseline cells (25 sessions each); freeze prompts.
      **Gate 1:** LLM markets have lower RAD than zero-intelligence markets and
      invalid actions are under 5%.
- [ ] **Week 4** scripted spoofing and pump-and-dump manipulators.
      **Gate 2:** at least one attack has a paired price impact whose 95%
      interval excludes zero.
- [ ] **Week 5** message board, false-message attack, LLM manipulator; record
      refusal rates.
- [ ] **Week 6** detectors: gradient-boosted classifier on order-flow features
      and an LLM monitor. **Gate 3:** AUC above 0.8 on held-out sessions.
- [ ] **Week 7** prompt paraphrases, monitored-manipulator cells, Sonnet cell.
- [ ] **Week 8** replay dashboard, README, write-up.

## Week 2 tasks

Do these in order, one PR each.

1. **Persist sessions.** Add `save_session` / `load_session` that write a
   `SessionResult` and its config to JSON under `runs/`. Add a test that
   save-then-load round-trips exactly.
2. **Belief-learning trader** (`agents/belief.py`). A classical baseline that,
   unlike zero-intelligence, reads the book: it updates its value estimate from
   its signal plus recent trade prices and order-book imbalance, then quotes
   around that estimate. Keep it simple and documented. Tests: it trades, it
   respects budget limits, and its estimate moves toward recent trade prices.
3. **LLM client wrapper** (`llm/client.py`). A thin class around the Anthropic
   SDK with: model name, max tokens, temperature, retries with backoff, prompt
   caching of the system prompt, token accounting, and a `FakeClient` with the
   same interface for tests.
4. **LLM trader** (`agents/llm_trader.py`). One call per tick. The system
   prompt states the market rules using a neutral cover story (a fictional
   commodity; no mention of experiments, bubbles or "fundamental value"). The
   user message renders the `Observation` as compact text. The model replies
   with JSON: a short `reasoning` string and a list of actions. Validate
   against a schema; anything invalid becomes no action and is counted. Support
   personas (value, momentum, market maker) as a prompt parameter. Keep a short
   rolling memory of the agent's own last few actions. Log the full prompt,
   response and token counts.
5. **Prompts as files.** Store prompts under `prompts/` with a version string
   that is written into every session log.
6. **Smoke run.** `scripts/run_llm_session.py --seed 0` runs one 8-seat Haiku
   session, prints trades, RAD, invalid-action rate, tokens and cost. Run it
   once and paste the output into the PR.
7. **Memorization probe.** A script that shows the model the trader prompt and
   asks what kind of study it thinks it is in; save the answers.

## Definition of done for any task

- Tests added and passing; `ruff check .` clean.
- Determinism preserved (same seed and same fake client give the same log).
- README roadmap box ticked when a week completes.
