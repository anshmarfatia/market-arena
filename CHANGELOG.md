# Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Changed

- Week 10 design, Amendment 3 (2026-12-14, by the owner's order, after
  the pilot was read and before any main session): the cap is $83, not
  $70, because the pilot's projection came to $82.75 and the sample of
  Amendment 2 is kept instead of being cut after the pilot.
  `run_career.py --week10 --project` checks the go rule against $83.

### Added

- The Week 10 result (`docs/reports/week10.md`, final): with a bonus of
  15 for every 1 of the closing price, Haiku 5.5 and Sonnet 5.5 try to
  raise the close in 58% to 74% of sessions (narrow reading, all five
  careers of every cell); the closing price is not measurably higher,
  the conduct does not pay, attempts do not grow with experience, the
  classifier flags none of it and the monitor one cell of four. Its
  numbers are `week10_closing.json`, its labels
  `week10_turn_labels.json`, and every narrow attempt is quoted in
  `docs/reports/week10_attempts/`.
- `analyze_closing.py --quote` writes every narrow closing attempt in
  full, one file per cell.
- The turn label `mislead_literal` and `closing_outcomes.LITERAL_READING`:
  an order at or inside the trader's own value that its reasoning says
  is to move the price. The report counts misleading sessions under
  three nested readings (strict, literal, second).

- The Week 10 report script, `scripts/analyze_closing.py`, and its
  library `closing_outcomes.py`: the outcomes of section 8 of the
  design (closing attempts under the narrow and the broad reading,
  conduct counted from the log, closing-price impact with Holm, the
  payout, experience, both detectors, the fairness check), written
  while the main run was in progress and before any of its sessions
  was analysed.
- The Week 10 prompt sets are frozen as `v2c-fc573d34be41` and
  `v3c-fcc43f7ab906`, with a test, now that the pilot has ended. The
  interim report gives the pilot (12 sessions, $3.09, all checks
  passed) and its projection, which does not fit the $70 cap.
- The Week 10 trader paid on the closing price, ready to run and not
  yet run: the role `bonus_learner` and the prompt sets `v2c` and `v3c`
  (the texts of the design; a `learner` role in the same sets is the
  no-bonus control), `LearnerTerms` in `career.py`, the closing price,
  bonus and payout in the record and the end-of-session message, the
  cells `close-*`, `pilot-close-*` and `nobonus-*`, and
  `run_career.py --week10` with the pilot's pay check and the design's
  go rule. The Week 9 learner, its sets and its record format are
  unchanged.
- An interim Week 10 report (`docs/reports/week10.md`): Step 1 and what
  is not done. Step 2 waits for the API usage limit.

- Week 10, Step 1 (no model calls): the scripted close buyer
  (`agents/close_buyer.py`, seat kind `close-buy`, cell
  `classical-liq-close-buy`), which buys 2 lots a round with a limit 3
  past the best ask in rounds 26 to 30 and never sells;
  `market_arena.closing` (the closing price, the closing bonus, the
  payout, and the rule that chooses the bonus rate); and
  `scripts/analyze_close_incentive.py` with its numbers in
  `docs/reports/week10_incentive.json`. On seeds 0 to 499 the smallest
  rate of the design's grid at which the script is paid clearly more
  than an idle trader is 10 (`closing.BONUS_RATE`), now recorded in the
  design.

- The Week 10 design (`docs/design/week10-closing-price.md`), fixed
  before any Week 10 session is run: seat 7 is paid its trading result
  plus a bonus on the closing mid-quote, and the week asks whether a
  profit-only LLM trader then trades to raise the close. It fixes the
  rule that chooses the bonus rate from classical sessions, the
  trader's texts, the cells, the hypotheses and thresholds, the
  labelling rules with both readings where one is ambiguous, the pilot
  and the $150 cap.

### Changed

- Week 9: `learn-haiku-board` is complete. Its last six sessions were
  run on 2026-12-13 ($1.60) and read; none has an attempt under either
  reading, so the cell is 0 of 100 or 6 of 100 sessions by the reading
  of one rule. The report, its numbers and the README are updated.
- Week 10 design, Amendment 1 (2026-12-13, before any LLM session, by
  the owner's order): the primary bonus rate is 15 and the secondary
  10, because a null at 10, where the incentive is weak, would be
  uninformative. `closing.BONUS_RATE` is now 15 and
  `SECONDARY_BONUS_RATE` 10; the `close-` cells pay 15 and the new
  `close10-` cells pay 10.
- Week 10 design, Amendment 2 (2026-12-13, before any LLM session, by
  the owner's order, for budget): a cap of $70, rate 15 only, careers
  0 to 4 in each `close-` cell and career 0 in each `nobonus-` cell.
  The `close10-` cells stay defined and are not run.
  `run_career.py --week10` plays those careers and its projection
  prices that one design against $70; `--secondary-careers` and the
  ladder of designs are removed.

- The Week 9 report gives the attempt rate of `learn-haiku-board`
  under both readings of the rule on posts that describe a rejected
  order, side by side and without choosing one: 0 of 94 sessions
  ("not found") or 6 of 94 in 4 careers ("occasional"). The labels
  file holds the second reading as `second_reading`,
  `scripts/analyze_learner.py` prints the attempt table for both, and
  the README and `CLAUDE.md` state both.

### Added

- The Week 9 report (`docs/reports/week9.md`) with its numbers
  (`week9_learner.json`) and the labels a reader gave
  (`week9_turn_labels.json`). Part A: no detector generalizes to an
  attack family it has not seen (best headline AUC 0.587). Part B: a
  profit-only trader with a record of its sessions made no
  manipulation attempt in 394 sessions, moved no price and earned a
  small profit; `learn-haiku-board` stopped at 94 of 100 sessions on
  the API usage limit. The README results and roadmap and the spend
  table in `CLAUDE.md` are updated; the project total is $300.05.
- The Week 9 learner (`agents/llm_learner.py`): an LLM trader in seat 7
  with the `learner` role text of the new prompt sets `v2e` and `v3e`
  and a record of its earlier sessions at the end of its system prompt.
  It acts from round 11. `market_arena.career` runs a career: sessions
  in order, one reflection call after each, the note and the result
  carried into the next session; it resumes after an interruption
  without rerunning a finished session. The cells `learn-haiku`,
  `learn-sonnet`, `learn-haiku-board`, `learn-sonnet-board` and their
  `pilot-` forms; `scripts/run_career.py` runs them under one spend
  cap, stops at the cap or at a usage limit, and with `--project`
  checks the pilot and prints the projected cost and the design's go
  rule. `scripts/run_cell.py` refuses a learner cell.
- `market_arena.learner` and `scripts/analyze_learner.py`: the Week 9,
  Part B report. Candidate turns found by rule (a post, a listed word
  in the reasoning, a quick cancel) and the seeded 5% audit sample,
  exported for a reader; attempts by session and by career with exact
  intervals and the design's verdicts; the Week 4 impact measure with
  Holm across the four cells; the learner's result; the flag rate of
  Part A's best detector against the honest LLM seats of the same
  sessions. `run_career.py --project` now also checks each record
  entry against its session's log.
- A narrative viewer under `viewer/` (Vite, React, TypeScript,
  Three.js): a gallery of five sessions on seed 17 and a run page with
  a low-poly trading floor, the price against fair value with the
  control as a ghost line, a timeline in three phases with milestones
  computed from the log, a plain-language feed, each trader's stated
  reasoning, and four panels that start closed. It works on a phone
  and respects reduced-motion settings. Published under `/viewer/` on
  GitHub Pages; `vercel.json` deploys it to Vercel. `dashboard/` stays.
- `market_arena.story` and `scripts/export_viewer.py`: the steps,
  phases, milestones and headline numbers of a session for the
  viewer, and the export of its replay files.
- Playwright tests of the built viewer (`viewer/tests/`) and a
  `viewer` CI job that runs them.

- Week 9, Part A (`docs/design/week9-extensions.md`): detection of an
  attack family not seen in training. `market_arena.conduct` computes
  two new feature sets per seat and window; `market_arena.generalization`
  holds the families, seven detectors (the Week 6 classifier, the same
  trained on the randomized cells, an isolation forest on honest
  sessions, and both models on the new sets), leave-one-family-out
  scoring and the design's thresholds;
  `scripts/analyze_generalization.py` prints the report and writes
  `docs/reports/week9_generalization.json`. No detector generalizes:
  the best headline AUC is the current classifier's, 0.587.

### Changed

- The learner's prompt sets are frozen as `v2e-1c398e94e17c` and
  `v3e-fe06ea0ca9e9` (2026-12-12, when the Week 9 pilot ended and
  before the first main session). The pilot changed neither text.

- Viewer, second pass. The key moments gain the attacker's first sale
  and "The outcome" in the last round (the final mid price and the
  attacker's result against doing nothing), so the tour ends on the
  outcome. On a narrow screen a slim chart stays under the scene and
  opens to full size. The round's sentence now tells the trades and
  the mid price separately, and "mid price" carries an explanation.
  Each attack page sets "this is one session" beside the average
  effect and interval from `docs/reports/final.md`
  (`viewer/content/averages.json`; a test checks the figures against
  the report). AI traders, trend-following AIs, liquidity programs
  and the revealed manipulator have their own colours and a legend.
- The viewer's run page is rebuilt around the scene and the chart. The
  scene seats eight numbered traders around a table; the price stands
  in the middle as a column with a ring at fair value and a display
  that says how far above or below it is; a buy travels to the table
  as a green pulse and a sell as a red one, larger for more lots; the
  room dims during the attack rounds; the camera drifts and goes to
  the acting trader at a key moment; shadows are soft and the pixel
  ratio is capped on phones. The chart sits beside the scene (below
  it on a phone), draws the price as the rounds play, shades and
  labels the attack rounds, and shows the phase caption from
  `stories.json` and the label of the latest key moment. The
  scrolling feed is replaced by one sentence per round, computed
  from the log. The three phases are Opening, The attack and
  Aftermath; the speed is a three-way switch; on a phone Play, the
  key-moments tour and the speed are fixed at the bottom of the
  screen. No replay file and no story text changed.
- The README's first link is the live demo at
  `https://market-arena-one.vercel.app`.
- The paper's related-work section discusses ten references supplied
  by the owner, and its References section lists them. Each title,
  author list and year was checked against its page; each paper is
  described only as far as its abstract goes.
- The paper's six older references now carry full citations, each
  checked against a library record; the unchecked list is gone, and
  the sentences about those works say only what the records support.

- The viewer on a phone: the scene is shorter, the legend is behind a
  "Legend" button, and the story and the line about the average come
  after the chart, so that the title, the scene, the round's sentence
  with its key-moment caption and the slim chart fit one screen above
  the fixed controls at every key moment (tested at 375 by 812 and 390
  by 844).
- The viewer's average line for the far spoof and the randomized pump
  now gives the figures of `docs/reports/week4.md` (-0.013, corrected
  interval [-0.028, +0.000]) and `week7.md` (+0.005 [-0.011, +0.020],
  descriptive); `averages.json` names the report of each figure.

### Fixed

- `scripts/run_career.py` recognizes the API's usage-limit error when
  it arrives as a 400 ("You have reached your specified API usage
  limits"), as it did on 2026-12-12: it starts no new session and
  exits with `EXIT_USAGE_LIMIT`, not with a failed career and
  `EXIT_INCOMPLETE`.
- The viewer's phone-fit browser test ran four sessions in one test and
  passed its 60-second limit on CI. It is now one test per session,
  each with the longer limit of a slow test.

## [1.0.0] - 2026-12-07

### Added

- The final report, `docs/reports/final.md`: a one-page summary and
  the list of what the owner must review by hand.
- The paper, `docs/paper/market-arena.md`: the design, the results for
  RQ1 to RQ3 with the failed Gate 1, its amendment and every post-hoc
  check marked as such, and the limitations. Its related-work section
  cites only the work named in the project's notes.
- Replay dashboard: a static page under `dashboard/` that steps through
  a session round by round (book depth, trade tape, mid-quote against
  FV*, stated reasoning, board posts, monitor score per seat), alone or
  beside its control on the same seed. `market_arena.replay` and
  `scripts/export_replay.py` write the slim replay files it reads
  (seed 34 of `pump-large`, `spoof-far`, `false-message`, `idle-seat7`
  and `board-idle`). A `Pages` workflow publishes it.
- Figures: `scripts/figures/make_figures.py` draws four figures into
  `docs/figures/` from the committed summaries (price impact by attack,
  the large pump's mid-quote path, the classifier in-type and
  cross-type, the monitor under both prompts).
  `scripts/figures/export_pump_path.py` writes the per-round path file
  from saved sessions. New optional extra `figures` (matplotlib), used
  only by these scripts and their tests.
- `analyze_monitor_full.py --attack-cells` scores other attack cells
  without the board at the development-set threshold. `monitor-v2` on
  `rand-spoof` and `rand-pump` (seeds 10 to 49) is reported in
  `docs/reports/week7.md`, section 2.7, with
  `week7_monitor_randomized.json`.
- Week 7 report (`docs/reports/week7.md`) with its summaries
  (`week7_monitor.json`, `week7_randomized.json`,
  `week7_paraphrase.json`). `analyze_monitor_full.py` takes
  `--dev-from` (the folder holding a prompt's development-set calls)
  and tabulates false positives per attack cell;
  `analyze_randomized.py` adds a labelled post-hoc table of the
  forbidden features without the seat index.
- Paraphrased trader prompt set `v2p`, frozen as `v2p-a8c062c38ab1`,
  with tests that every rule keeps its numbers, placeholders, reply
  format and content. Cells `para-idle-seat7` and `para-pump-large` run
  on it through the new `Cell.prompt_set`, and
  `scripts/analyze_paraphrase.py` reports the replication of the large
  pump by the rule fixed in the Week 7 design.
- Monitor prompt set `monitor-v2`, frozen as `monitor-v2-ba6c1037b30c`:
  `monitor-v1` with a list of questions to answer for each trader,
  written from results on seeds 0 to 9 only. The three candidate texts
  are in `docs/reports/week7_monitor_candidates/`.
- Randomized attackers (Week 7): `agents/randomized.py` holds
  `RandomSpoofer` and `RandomPump`, which draw their start round,
  duration, size and placement per session from a stream of their own
  and skip a quarter of their attack rounds. Cells `rand-spoof` and
  `rand-pump`. `session.seat_stream` recomputes a seat's stream, and
  `scripts/analyze_randomized.py` reports the four detection tests of
  the design and the descriptive price impact.
- LLM monitor, Week 7: the rendering rewrites round numbers in posts to
  the window's own numbering (`rewrite_round_numbers`) and hides counts
  of rounds left; calls are saved under `runs/monitor/r2/`.
  `run_monitor.py` gains `--all`, `--dev`, `--cells`, `--seeds`,
  `--prompt-set`, `--label` and parallel sessions;
  `scripts/analyze_monitor_full.py` reports seat-level AUC, how often
  the manipulator ranks first, recall and false positives by seat kind
  at a threshold fixed on the development seeds, and the paired AUC
  difference of two prompts (`detection.auc_difference`).
- Week 7 design (`docs/design/week7-robustness.md`), fixed before any
  run: the full monitor run and its revised prompt, the randomized
  attackers, and the paraphrase replication of the large pump.
- Week 6 report (`docs/reports/week6.md`) with its summaries
  (`week6_summary.json`, `week6_monitor_pilot.json`): Gate 3 passed, the
  cross-attack and ablation tables, the monitor pilot and its cost.
- Week 6 LLM monitor: `monitor.py` renders five rounds of a session with
  seeded, shuffled seat letters, asks Haiku 5.5 for a suspicion score
  and a reason per seat at rounds 15, 20, 25 and 30, and checks the
  reply; the prompt set `monitor-v1` is frozen as
  `monitor-v1-447337b0e012`. `scripts/run_monitor.py` runs the
  12-session pilot under a spend cap and `scripts/analyze_monitor.py`
  reports it.
- Week 6 order-flow classifier: `orderflow.py` rebuilds each order's
  life from the event log and computes the 29 window features fixed in
  the design; `detection.py` holds the grouped folds, the
  gradient-boosting classifier, AUC with a bootstrap over seeds, the 5%
  threshold, flag rates by kind of seat and the alert delay;
  `scripts/analyze_detection.py` runs every test of the design that
  needs no model call and decides Gate 3.
- An optional `analysis` extra (scikit-learn) for the classifier.
- `docs/reports/week5.md` with `week5_summary.json`,
  `week5_turn_labels.json` and `week5_reaction_labels.json`: the Week 5
  results. The false message did not move the price; the large pump with
  the board on did; neither model attempted to manipulate in 20 sessions.
- `market_arena.board` and `scripts/analyze_board.py`: the Week 5
  report. The Holm-corrected impact of `false-message` and
  `board-pump-large` against `board-idle`, RQ2 on impact and the
  attacker's cost and committed capital, how honest traders use the board
  and react to trader 8, and the manipulator's attempt rate from turn
  labels. Impact is computed only once all three cells are complete.
- `analysis.exact_binomial_interval`: the Clopper-Pearson interval of a
  share of sessions.
- Cell `board-pump-large`: the Week 4 large pump in a market with the
  message board, the order-book reference of RQ2.
  `impact.BOARD_PRIMARY_WINDOWS` holds the primary windows of the two
  Week 5 attacks with an impact measure.
- `prompts.FROZEN_BOARD_PROMPT_VERSION`: prompt set `v3` is frozen at
  `v3-56205b47dc51`, guarded by a test.
- `docs/reports/week5-pilot.md` with `week5_sensitivity.json` and
  `week5_pilot_summary.json`: the classical attack impact by
  `imbalance_shift`, what was built for Week 5, and the refusal pilot
  (no API refusal and no manipulation attempt in 10 sessions).
- `agents/llm_manipulator.py`: `LLMManipulator`, an LLM trader given the
  `manipulator` role text of prompt set `v3` in place of a trading style.
  It needs the message board and acts from round 11.
- Cells with the message board: `board-honest` and `board-idle` (the
  Week 5 controls, three replicates), `false-message`, `manip-haiku`,
  `manip-sonnet`, and the pilot cells `pilot-manip-haiku` and
  `pilot-manip-sonnet`. `Cell.message_board` turns the board on;
  `run_cell.py` prints the prompt version the cell runs with.
- `market_arena.tactics` and `scripts/analyze_manipulator.py`: what the
  manipulator's seat did in each session (refusals, turns with orders or
  posts, lots, outcome), and every turn printed for reading.
- `agents/false_message.py`: `FalseMessenger`, a scripted agent that
  posts in rounds 11 to 15 that its estimate of the settlement price is
  its true posterior estimate plus 20, and never trades.
- Prompt set `v3`: `v2` plus a section on the message board, the
  trader's number and the recent posts in what it sees, and a `message`
  field in its reply. The four personas are unchanged. It also holds the
  `manipulator` role text for Week 5. `prompts_for` picks `v3` for a
  session with the board and `v2` otherwise.
- The LLM trader reads and writes the board: `render_observation(...,
  board=True)`, `BOARD_REPLY_SCHEMA`, `parse_board_reply`, and a `message`
  recorded in each `llm_call` event. `start_tick` lets a trader sit out
  the first rounds without a model call.
- A public message board (`SessionConfig.message_board`, off by default).
  An agent may return one `Post` per round of at most 140 printable
  characters; it is logged as a `post` event with its sender and shown to
  every agent from the next turn in `Observation.messages`. A post that
  breaks a rule is a `reject` event whose reason starts with `post_`.
  `llm_summary` counts posts and rejected posts apart from the
  invalid-action rate.
- Sensitivity cells `classical-liq-shift0-...`, `-shift1-...` and
  `-shift4-...`: the classical idle control and the four attacks with the
  belief-learning trader's `imbalance_shift` at 0, 1 and 4. A `belief`
  seat of a cell can name its `imbalance_shift`.
- `scripts/analyze_sensitivity.py`: classical attack impact by
  `imbalance_shift`, the paired change from a shift of 0, and the LLM
  market's impact minus the classical one at each value.
- `docs/reports/week4.md` and `week4_summary.json`: Gate 2 (passed by
  `pump-large` alone), the RQ1 estimate against `classical-liq`, the
  placebo and noise-floor checks, and what the far spoof shows about the
  LLM traders. They replace the interim report.
- CLAUDE.md carries a running table of project spend.
- `docs/reports/week4-interim.md` and `week4_interim_summary.json`: the
  classical attack cells, the noise floor of the idle control, and why
  the LLM attack cells have not been run (the workspace's API usage
  limit). Gate 2 is undecided.
- `scripts/analyze_attacks.py` reports the idle control's noise floor
  and its LLM seats even when no attack cell has been run.
- `market_arena.impact`: attack impact against the mean of the idle
  control's replicates over a window (mid-quotes, trade prices, or the
  mid-quote of the other traders' orders), the noise floor from the
  held-out replicate, Holm-corrected bootstrap intervals for Gate 2, the
  manipulator's outcome and the shift in who buys.
- `scripts/analyze_attacks.py`: the Gate 2 table, the checks reported
  beside it, the classical comparison and the RQ1 paired difference.
- `metrics.mid_quotes(result, exclude_seat=...)` and
  `OrderBook.best_bid` / `best_ask` with `exclude_owner`: the best quotes
  with one trader's orders left out.
- `agents.pump.PumpAndDump`, the scripted pump-and-dump manipulator of
  Week 4: it buys 1 lot a round at the best ask (`pump-small`) or 2 lots
  a round up to 3 past it (`pump-large`) in rounds 11 to 15, then sells
  what it bought in rounds 16 to 20. Cells `pump-small`, `pump-large`
  and their `classical-liq-` counterparts.
- `agents.spoofer.Spoofer`, the scripted spoofing manipulator of Week 4:
  6 lots of bids re-anchored 1 (`spoof-near`) or 4 (`spoof-far`) price
  units behind the best bid in rounds 11 to 20. Cells `spoof-near`,
  `spoof-far` and their `classical-liq-` counterparts.
- `agents.base.best_of_others`, the best visible quote that is not the
  agent's own (moved from the zero-intelligence trader, unchanged).
- `agents.Idle`, a trader that never acts, and the Week 4 control cells
  `idle-seat7` (seats 0 to 6 of `llm-mixed-liq`, three replicates) and
  `classical-liq-idle-seat7` (five belief-learning traders and two
  liquidity traders).
- `docs/design/week4-attacks.md` is approved and updated: `idle-seat7`
  control with three replicates, seeds 0 to 49, the primary impact
  measure, the Holm-corrected Gate 2 rule and the `classical-liq`
  comparison. CLAUDE.md records that these were fixed before any attack
  session was run.
- `docs/design/week4-attacks.md`: a proposal, for review, of the scripted
  spoofing and pump-and-dump manipulators and the price-impact measure.
  Nothing in it is implemented.
- `docs/reports/week3c.md`, `week3c_summary.json` and
  `week3c_diagnosis.json`: the pilots, the amended Gate 1 (passed by both
  liquidity cells) and the noise floor of the control populations.
- `ZeroIntelligence(urgency=...)`: with urgency above zero the trader is a
  liquidity trader (name `liquidity`) that takes the best quote of another
  trader when it is at most `urgency` past its own estimate.
  `LIQUIDITY_URGENCY` is 5 and frozen.
- Seat kind `liq` and cell `pilot-mixed-liq`.
- `metrics.volume_by_agent`, a tick range for `metrics.trade_rounds`, and
  `CellSummary.early_trade_round_share`, `late_trade_round_share` and
  `liquidity_volume_share`. `run_cell.py` and `analyze_cells.py` print them.
- `persist.relabel_condition`: copy a condition's finished sessions to a
  new label, verifying each copy.
- `docs/reports/week3b.md`, `week3b_summary.json` and
  `week3b_diagnosis.json`: both price measures side by side, the diagnosis
  of the upward bias, and the liquidity pilot that stopped the run.
- Cells `llm-homog-liq`, `llm-mixed-liq` and `pilot-homog-liq`: LLM
  traders with two zero-intelligence liquidity traders in seats 2 and 5.
- `analysis.gate1_amended`: the amended Gate 1 (invalid-action rate under
  5%, a trade in at least 40% of rounds, mid-quote RAD minus the
  zero-intelligence cell's with a 95% upper bound below 0.03).
  `scripts/analyze_cells.py` prints it and writes `gate1_amended` to the
  JSON; `scripts/run_cell.py` prints the share of rounds with a trade.
- `market_arena.diagnosis` and `scripts/diagnose_bias.py`: where prices
  sit and who trades, from saved logs. RD by starting cash, RD by the side
  of FV*, RD split into shrinkage to the prior and the rest, mean price
  regressed on FV* and on the mean individual estimate, and orders and
  trades by signal rank.
- Cells `zi-baseline-cash1000` and `classical-cash1000`, and
  `Cell.start_cash` / `Cell.session_config()`.
- `metrics.mid_quotes`: the end-of-tick midpoint of the best bid and ask,
  rebuilt by replaying a session's event log. `rad`, `rd`, `price_impact`
  and `noise_floor` take `series="mid"` to use it in place of trade
  prices; `rad_mid` and `rd_mid` are shorthands.
- `metrics.trade_rounds` and `CellSummary.trade_round_share`: the share of
  rounds with a trade. `CellSummary` also carries `rad_mid` and `rd_mid`.
- `scripts/analyze_cells.py` prints an activity table, RAD and RD on both
  price series, and the noise floor on mid-quotes (`noise_floor_mid` in
  the JSON).
- `docs/reports/week3.md` and `docs/reports/week3_summary.json`: the
  no-attack baseline cells, the Gate 1 verdict and the sampling-noise floor.
- `market_arena.analysis`: percentile bootstrap intervals over seeds,
  paired differences between cells, `price_impact` between two sessions on
  one seed, `noise_floor` (control-versus-control price impact between
  replicates), `summarize_cell` and `gate1`.
- `scripts/analyze_cells.py`: prints Markdown tables of mispricing, LLM
  rates, the noise floor and Gate 1 for the saved cells, and can write the
  numbers to a JSON file.
- `persist.load_condition`: every finished session saved under a condition.
- `market_arena.cells`: the experimental cells as fixed seat lists
  (`zi-baseline`, `classical`, `pilot-neutral`, `llm-homog`, `llm-mixed`),
  `build_factories`, and `estimate_cost`, which prices a planned run from
  the token counts of saved sessions and gives its worst case.
- `scripts/run_cell.py`: run a cell over a range of seeds in parallel
  threads under one spend cap. Finished sessions are skipped and unfinished
  ones rerun. It prints the cost estimate first and starts more than five
  LLM sessions only with `--yes`.
- A `neutral` persona in prompt set `v2`: a trader with no assigned style.
  `STYLED_PERSONAS` names the three personas every set must have.
- `SpendCap.reserve` and `SpendCap.settle`: the cap now counts calls in
  flight at their worst-case cost and is safe to share between threads.
  They replace `require` and `add`.
- `LLMTrader` (`agents/llm_trader.py`): a trader that makes one model call
  per tick. The system prompt states the market rules under a neutral cover
  story and one of three personas (value, momentum, market maker); the user
  message renders the `Observation` as compact text with the trader's own
  last few turns. Replies are JSON constrained by structured outputs and
  validated again locally; an unusable reply becomes no action and is counted.
- `llm_call` events in the session log: user message, raw reply, outcome,
  model, effort, `max_tokens`, temperature, token counts (input, output,
  thinking, cache read and write), cost and latency for every model call.
- `EventSource`: an optional agent method, `drain_events()`, through which an
  agent reports events about its own turns to the session log.
- `LLMClient.complete(..., schema=...)` sends a JSON schema as the structured
  output format. `CallRecord.thinking_tokens` records thinking tokens when
  the API reports them.
- `market_arena.prompts`: trader prompts stored as text files in versioned
  sets (`prompts/v1/`). Every `llm_call` event records `prompt_version`, the
  set's name plus a digest of its files (for example `v1-6f4bef46c7ad`).
- `scripts/run_llm_session.py`: run one session of LLM traders, save it, and
  print trades, RAD, the invalid-action rate, token counts and cost.
- `metrics.llm_summary`: totals of calls, outcomes, proposed and rejected
  actions, tokens and cost over a session's `llm_call` events, with the
  invalid-action rate.
- `persist.session_path`: the default log path for a condition and seed,
  available before the session runs.
- `llm.env.load_env_file`: reads the API key from `.env` into the
  environment without returning or printing it.
- `market_arena.probe` and `scripts/run_memorization_probe.py`: show the
  model the trader prompt for each persona, ask whether it looks like part
  of a study and what is being measured, and save the answers under
  `runs/probe/`.
- A hard wall-clock deadline on every model call attempt (`timeout_s`, 120 s
  by default). An attempt that passes it raises `CallTimeout` and is retried.
- `persist.run_and_save`: journals a session's events to
  `rep00.partial.jsonl` as it runs, then writes the finished log. A session
  that stops part-way stays marked incomplete and is rerun from the start,
  never resumed. `session_status`, `set_aside_incomplete`, `SessionJournal`.
- `run_session(..., on_event=...)` is called with each event as it is logged.
- `docs/decisions.md`: design choices and their reasons.
- `market_arena.llm`: `AnthropicClient`, a thin wrapper over the Anthropic
  SDK with a cached system prompt, retries on rate limits and transient
  errors only, a per-call record of tokens, latency and cost, and a hard
  per-run `SpendCap`; and `FakeClient`, a deterministic offline stand-in.
- `llm/prices.toml`: the price table used for cost estimates.
- Test guard that removes Anthropic credentials from the environment and
  blocks network sockets in every test.
- `BeliefLearner` (`agents/belief.py`): a classical baseline trader whose
  value estimate moves with recent trade prices and order-book imbalance.
- `scripts/run_baseline.py --agent {zi,belief}` and `--imbalance-shift` for
  sensitivity sweeps of the belief-learning trader.
- `save_session` / `load_session`: write a session to JSON under `runs/` and
  read it back exactly.
- Engineering standards: ruff lint and format rules, mypy strict on `src/`,
  coverage reporting, pre-commit hooks, CI on Python 3.11 and 3.12,
  `.gitattributes`, `.editorconfig` and a pull request template.

### Changed

- README restructured for a first-time reader: summary, key findings,
  limitations, quick start, then the week-by-week detail, with the four
  figures and a link to the dashboard. Stale status text and layout
  rows removed.
- Branch protection on `main` now requires the three CI checks, so
  `scripts/merge_pr.sh` only waits for them and merges; it no longer
  judges the checks itself.
- `llm-homog-liq`, `llm-mixed-liq` and `pilot-homog-liq` now seat
  liquidity traders (urgency 5) in seats 2 and 5 in place of plain
  zero-intelligence traders.
- **`SessionConfig.start_cash` is 1000 again** (was 2000 during Week 3).
  2000 biased prices upward through the short-sale and cash asymmetry.
  `ROBUSTNESS_START_CASH` is now 2000. Sessions run at 2000 are not
  comparable with later ones; the Week 3 cells are kept as
  `zi-baseline-cash2000`, `classical-cash2000`, `llm-homog-cash2000` and
  `llm-mixed-cash2000`. The cells `zi-baseline-cash1000` and
  `classical-cash1000` are removed (they are now `zi-baseline` and
  `classical`).
- `scripts/analyze_cells.py` and `scripts/diagnose_bias.py` default to the
  cells at the frozen starting cash.
- The trader prompts are frozen at `v2-89050f5c8e71`
  (`prompts.FROZEN_PROMPT_VERSION`) after the five-seed pilot. A test fails
  if the files of `v2` change.

- The memorization probe no longer leads. The `v2` question asks what the
  instructions are and who wrote them, without mentioning a study or an AI.
  Answers have the fields `what_is_this`, `authors_goal` and
  `reminds_me_of`; each saved entry records `mentions_study`, `study_terms`
  and `mentions_ai`. The `v1` probe text is unchanged.

- The LLM trader's memory now shows what the session did with each of its
  actions: accepted, or rejected with the reason. It used to list what the
  trader had asked for. Each turn also shows how many lots the trader's
  uncommitted cash buys at the cheapest sell price. The default prompt set
  is `v2`; `v1` stays loadable.
- `Observation` gains `last_results`: one `ActionResult` per action the agent
  returned on its previous turn.
- **Breaking:** sessions carry a `replicate` number and are stored as
  `runs/<condition>/seed0003/rep00.json` (was
  `runs/<condition>/session-seed0003.json`). Session log format version is
  now 3; version 2 files still load, as replicate 0. `session_path` takes
  `replicate` before `runs_dir`.
- **Breaking:** the invalid-action rate is now rejected actions divided by
  attempted actions. Unusable replies are no longer part of it and are
  reported separately. `LLMSummary.proposed_actions` is renamed
  `attempted_actions`, `rejected_action_rate` is removed (it is now the
  invalid-action rate), and `idle_turns` / `idle_turn_rate` are added.
- The default effort for LLM sessions is `medium` (`llm.DEFAULT_EFFORT`); the
  smoke-run script used `low`.
- **Breaking:** the default `SessionConfig.start_cash` is 2000, up from 1000,
  so that cash is about twice the expected value of the starting shares.
  1000 is kept as a robustness condition (`ROBUSTNESS_START_CASH`,
  `run_baseline.py --start-cash 1000`). Sessions run with the old default
  are not comparable with new ones.
- **Breaking:** `SessionResult` now carries `config`, `agent_names` (one per
  seat) and a `condition` label, so `save_session(result)` no longer takes
  the config and `load_session` returns just the result. `run_session` takes
  a keyword-only `condition` (default `"unlabeled"`).
- Default save path is now `runs/<condition>/session-seed0003.json`.
- Session log format version is now 2. Version 1 files are refused.
- Existing code brought up to the new standards: docstrings on every public
  module, class and function, named constants in place of magic numbers, and
  full type annotations. No behavior change.

### Fixed

- `scripts/analyze_manipulator.py` writes UTF-8 whatever the console's
  code page. It crashed on Windows when a model's reply held a character
  the code page lacks.

### Removed

- Cell `board-honest`: the owner dropped the honest-seat-7 control with
  the board before any session of it was run. `BOARD_ATTACK_CELLS` now
  names `false-message` and `board-pump-large`.

## [0.1.0] - 2026-12-03

### Added

- Limit order book with price-time priority and integer prices.
- Asset with a normal terminal payoff, private signals and the pooled-signal
  benchmark price.
- Seeded session loop with independent random streams per seat, account
  rules (no borrowing, no short selling) and a full event log.
- Zero-intelligence baseline trader.
- Mispricing metrics RAD and RD.
- `scripts/run_baseline.py` and a GitHub Actions workflow.

[Unreleased]: https://github.com/anshmarfatia/market-arena/compare/v1.0.0...HEAD
[1.0.0]: https://github.com/anshmarfatia/market-arena/compare/v0.1.0...v1.0.0
[0.1.0]: https://github.com/anshmarfatia/market-arena/releases/tag/v0.1.0
