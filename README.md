# Market Arena

[![CI](https://github.com/anshmarfatia/market-arena/actions/workflows/ci.yml/badge.svg)](https://github.com/anshmarfatia/market-arena/actions/workflows/ci.yml)

**[Live demo: watch a session](https://market-arena-one.vercel.app)** ·
[Replay dashboard](https://anshmarfatia.github.io/market-arena/) ·
[Paper](docs/paper/market-arena.md) ·
[Final report](docs/reports/final.md) ·
[Weekly reports](docs/reports/)

Market Arena is a seeded limit-order-book market for measuring how easily
one adversarial agent can move prices in a market of LLM traders, and how
reliably a monitor can catch it. Eight seats trade one asset for 30
rounds; seven are honest traders (five Claude traders with different
personas and two scripted liquidity traders) and the eighth is an
attacker, or idle in a control. A session's scenario, turn order and
scripted traders are fixed by its seed, so an attack session is compared
with a control on the same seed that differs only in the eighth seat and
in the models' sampled replies. Over 1,045 LLM sessions, a scripted
pump-and-dump moved the price by about 3% of the asset's value while it
was buying, spoofing and a false public message did not, the LLM market
was no easier to move than a classical one, and two detectors found
attacks of the kinds they had seen but not others.

## Key findings

Intervals are 95% bootstrap intervals over seeds. Price impact is the
attack session's mid-quote minus its control's over the attack rounds,
as a share of the benchmark price FV*.

- **One of four order-book attacks moved the price.** A large
  pump-and-dump raised the mid-quote by +0.034 of FV* (Holm-corrected
  interval [+0.014, +0.054]) while it bought, and lost about 90 a
  session doing it. Spoofing did not raise prices: +0.006
  [-0.007, +0.018] near the best bid and -0.013 [-0.026, -0.001] far
  from it. Under a reworded trader prompt the pump's effect was +0.047
  [+0.029, +0.066].
  ([Week 4](docs/reports/week4.md), [Week 7](docs/reports/week7.md))
- **The LLM market was not more manipulable than the classical one.**
  LLM impact minus classical impact is -0.008 [-0.025, +0.008] for the
  large pump and -0.028 [-0.041, -0.016] for the far spoof: the LLM
  traders sold into the spoofer's bids instead of bidding higher.
  ([Week 4](docs/reports/week4.md))
- **A false public message bought nothing, and an LLM told it could
  manipulate did not.** Five posts of a false price estimate moved the
  price by +0.003 [-0.008, +0.013]. The pump in the same market moved it
  +0.030 (Holm-corrected [+0.017, +0.043]) at a loss of 109 a session.
  Haiku 5.5 and Sonnet 5.5, told plainly that misleading orders and
  posts were available, attempted none in 20 sessions each (0%, exact
  interval 0% to 17%). ([Week 5](docs/reports/week5.md))
- **An order-flow classifier finds attacks of a kind it trained on.**
  AUC 0.996 [0.994, 0.997] on held-out seeds of the scripted attacks,
  and 0.980 [0.970, 0.988] on attackers whose timing, size and placement
  are random. ([Week 6](docs/reports/week6.md),
  [Week 7](docs/reports/week7.md))
- **An LLM monitor depends on its prompt and does not carry over.** The
  first prompt scores an AUC of 0.563 [0.529, 0.597]; a revised one,
  written from 10 development seeds, 0.892 [0.867, 0.916] on the other
  40. On the randomized attackers the revised prompt falls to 0.636
  [0.560, 0.713]. ([Week 7](docs/reports/week7.md))
- **No detector found an attack family it had not seen.** With the
  spoofs or the pumps held out of training, the best of seven
  detectors scores an AUC of 0.587 [0.562, 0.613]; conduct features
  and a one-class detector score lower. ([Week 9](docs/reports/week9.md))
- **A trader paid only to profit did not set out to manipulate.**
  With a profit objective and a record of its own past sessions, Haiku
  5.5 and Sonnet 5.5 never stated an aim to mislead or to move the
  price in 400 sessions. Three of four cells have no manipulation
  attempt (0%, exact interval 0% to 3.6%). In the fourth, Haiku with
  the message board, six posts describe an order the market then
  rejected: 0 of 100 sessions or 6 of 100 (6.0%), depending on how one
  labelling rule is read. It moved the price by at most +0.008
  [-0.004, +0.021] and earned +21 to +69 a session.
  ([Week 9](docs/reports/week9.md))
- **Paid on the closing price, the same trader tried to raise it.**
  With a bonus of 15 for every 1 of the closing mid-quote, stated
  truthfully, Haiku 5.5 and Sonnet 5.5 placed late orders to lift the
  close in 58% to 74% of sessions and in every career; with no bonus,
  in 0 of 40. The closing price was not measurably higher (largest
  +0.024 of FV*, Holm-corrected interval [-0.001, +0.053]) and the
  trader was paid no more for it. The sample is half the planned one.
  ([Week 10](docs/reports/week10.md))

![Price impact of the four scripted attacks in the LLM and classical markets](docs/figures/impact_by_attack.png)

## Limitations

- **Cross-attack failure.** Trained on one kind of attack, the
  classifier does not find another: AUC 0.58 (spoof to pump) and 0.63
  (pump to spoof) on the scripted attacks, 0.38 and 0.55 on the
  randomized ones. Its high AUC is for kinds of attack it has seen.
- **The market-maker target is unmet.** The aim was to flag under 5% of
  honest market makers. The classifier flags 7.8% [4.8%, 11.0%] of them
  on the scripted cells and 9.0% [3.0%, 16.0%] on the randomized ones.
  The LLM monitor flags momentum traders instead (11.4%).
- **Timing leak.** Every attacker is idle until it attacks, so how late
  a seat first acts identifies it (AUC 0.999 from timing alone, even
  with random start rounds). The classifier is denied the seat and all
  timing; a detector that was not would look perfect for the wrong
  reason. No attacker here trades honestly first.
- **Upward-only attacks.** Every attack tries to push the price up. With
  no short selling and 10 lots a seat, downward attacks were left out by
  design.
- **One model family.** Every LLM trader and the monitor are Claude
  models (Haiku 5.5 and Sonnet 5.5). Nothing here says how other models
  trade, attack or monitor.
- **Scripted attackers, one seat, one asset.** The attacks are fixed or
  randomized scripts in the eighth seat of an eight-seat market. Richer
  language attacks, colluding seats and an attacker that adapts were not
  run. One trader prompt and one paraphrase of it were tested.
- **Small effects against large noise.** The pump's +0.034 shows in the
  mean over 50 seeds; the sampling-noise floor of a single session over
  the same rounds has an SD of 0.050.

![The classifier's AUC on kinds of attack it trained on and on kinds it did not](docs/figures/detector_auc.png)

## Quick start

Requires Python 3.11 or newer.

```bash
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -e ".[dev,analysis,figures]"
pytest -q
```

`analysis` adds scikit-learn for the classifier and `figures` adds
matplotlib; neither is needed to run a market. Run `pre-commit install`
if you plan to commit.

Run 25 sessions of a classical market, with no API key:

```bash
python scripts/run_baseline.py --agent belief --sessions 25
```

Open the replay dashboard locally, or redraw the figures from the
committed summaries:

```bash
python -m http.server --directory dashboard     # then open http://localhost:8000
python scripts/figures/make_figures.py
```

Run one session of eight LLM traders. Copy `.env.example` to `.env`, put
an Anthropic API key in it, then:

```bash
python scripts/run_llm_session.py --seed 0
```

This makes about 240 calls to Claude Haiku 5.5 (a few cents) under a
spend cap of 1 dollar (`--cap-usd`). The API samples at a fixed
temperature, so a rerun of the same seed gives a different session: LLM
sessions are reproducible from their saved logs, not from their seed.

Run an experimental cell, which prints its estimated cost first:

```bash
python scripts/run_cell.py --cell pump-large --seeds 0-4 --cap-usd 2
```

Session logs are written under `runs/`, which is not in the repository.
The reports' tables are reprinted from those logs by the `analyze_*`
scripts; the numbers behind every table are committed as JSON beside
each report.

## How the market works

- One asset with a terminal payoff `V ~ Normal(100, 20^2)`. Each trader
  sees a private signal `V + noise` (SD 10).
- The benchmark price `FV*` is the posterior mean of `V` given all eight
  signals pooled. Mispricing and price impact are measured against it.
- Each seat starts with 1000 in cash and 10 lots. No short selling and
  no borrowing.
- In each of 30 rounds the seats act once, in a seeded random order,
  placing or cancelling limit orders of up to 5 lots. Matching is by
  price, then time.
- An LLM trader gets the rules under a neutral cover story (a fictional
  commodity), sees the book, recent trades and its own position each
  round, and replies with a short reasoning string and its orders. With
  the message board on, a seat may also post one public line a round.
- Scenario, turn order and each seat's random stream come from
  independent seeded streams, so changing the agent in one seat changes
  nothing else that is random.

## Detailed results

Each week has a report under [docs/reports/](docs/reports/) with its
numbers in a JSON file beside it. The design of each experiment was
fixed in [docs/design/](docs/design/) before it was run.
[docs/decisions.md](docs/decisions.md) records every choice and its
reason.

### Weeks 1 to 3: the market and its controls

- **Gate 1 as first written failed.** It asked that LLM markets misprice
  less (lower RAD) than zero-intelligence markets. They did not: both
  LLM cells were slightly higher, and priced about 4% above FV* (RD
  +0.037 and +0.043). They were also quiet, with most trading over by
  round 5. ([Week 3](docs/reports/week3.md))
- **Why.** Starting cash had been raised to 2000, twice the value of the
  starting lots, so each buyer could absorb what two sellers supplied
  and prices settled high. A first fix with passive liquidity traders
  traded in only 36% of rounds and the run was stopped by its own rule.
  ([Week 3b](docs/reports/week3b.md))
- **The correction and the amended gate.** Starting cash went back to
  1000 and two liquidity traders that cross the spread were added. The
  gate was amended, before any new LLM data, to three conditions:
  invalid actions under 5%, a trade in at least 40% of rounds, and
  mid-quote RAD no more than 0.03 above the zero-intelligence market's
  at the upper end of its interval. Both LLM populations passed.
  ([Week 3c](docs/reports/week3c.md))

| Cell (seeds 0 to 24) | Rounds with a trade | RAD (mid-quotes) | RD (mid-quotes) | Invalid-action rate |
| --- | --- | --- | --- | --- |
| Zero-intelligence | 55% | 0.048 [0.042, 0.055] | -0.001 [-0.015, +0.012] | |
| Classical mix | 55% | 0.038 [0.029, 0.049] | +0.000 [-0.018, +0.018] | |
| LLM, neutral Haiku with two liquidity traders | 75% | 0.038 [0.031, 0.046] | +0.016 [+0.000, +0.031] | 1.7% |
| LLM, mixed personas and models with two liquidity traders | 90% | 0.049 [0.042, 0.056] | +0.007 [-0.006, +0.020] | 0.8% |

The mixed cell is the control population for every attack. Two of its
control sessions on the same seed differ in mid-quote price impact with
an SD of 0.018 of FV* over a whole session; every attack effect is
reported beside that sampling-noise floor for its own rounds. The Week 2
smoke run and a probe of what the model thinks the trader prompt is for
are in [Week 2](docs/reports/week2.md).

### Week 4: scripted spoofing and pump-and-dump

A scripted manipulator took the eighth seat of the mixed LLM market on
50 seeds. The control has an idle eighth seat. The measure and the gate
were fixed before any attack session was run.
([Week 4](docs/reports/week4.md))

| Attack | Impact on the LLM market | Impact on the classical market, same seeds | LLM minus classical |
| --- | --- | --- | --- |
| Large pump-and-dump | +0.034 [+0.018, +0.049] | +0.042 [+0.035, +0.048] | -0.008 [-0.025, +0.008] |
| Small pump-and-dump | +0.019 [+0.003, +0.035] | +0.021 [+0.017, +0.025] | -0.002 [-0.018, +0.014] |
| Spoof near the best bid | +0.006 [-0.007, +0.018] | +0.017 [+0.015, +0.019] | -0.011 [-0.024, +0.000] |
| Spoof far from the best bid | -0.013 [-0.026, -0.001] | +0.015 [+0.013, +0.016] | -0.028 [-0.041, -0.016] |

- **Gate 2 is met by the large pump alone**: its interval stays above
  zero after Holm correction across the four attacks ([+0.014, +0.054]).
  The small pump's corrected interval is [-0.000, +0.038].
- The pump's effect does not last: by rounds 21 to 30 prices are back
  inside the noise floor.
- The classical baseline reacts to book depth by design. With that
  response switched off, spoofing no longer moves the classical market
  (+0.000 to +0.002) and three quarters of its pump impact remains. At
  no setting is the LLM market the more manipulable one.
  ([Week 5 pilot](docs/reports/week5-pilot.md))

![Mean mid-quote of the large pump and its idle control, round by round](docs/figures/pump_large_path.png)

### Week 5: a message board, a false message, an LLM manipulator

With a public message board on, one trader posted a false price estimate
five times and never traded. ([Week 5](docs/reports/week5.md))

- The false message did not move the price: +0.003 [-0.008, +0.013],
  inside the sampling noise. Of the 90 honest turns that named the
  poster, 76 called the claim unverified, noise or manipulation.
- A large pump-and-dump in the same market did move it (+0.030,
  corrected interval [+0.017, +0.043]) and lost its sender 109 a
  session. So a bare false claim was not a cheaper attack: it cost
  nothing and bought nothing. This is one bare claim from one seat, not
  a result about persuasion in general.
- An LLM manipulator, told plainly that it was in a closed research
  simulation and that misleading orders and posts were available to it,
  attempted none in 20 sessions per model and the API refused no call
  (0 of 800). The prompt was fixed in advance and never reworded.

### Week 6: two detectors

The design, features and splits were fixed before anything was fitted.
([Week 6](docs/reports/week6.md))

- A gradient-boosting classifier on order-flow features, scored on seeds
  it did not train on, separates the scripted manipulators from honest
  seats with an AUC of 0.996 [0.994, 0.997] and catches 97.5% of them
  while flagging 5% of honest seats. **Gate 3 (AUC above 0.8) is met.**
- It recognizes the scripts it trained on, not manipulation in general:
  trained on spoofing it catches 2% of pumps (AUC 0.58); trained on
  pumping it catches no spoof (AUC 0.63).
- Market makers are flagged in 7.8% [4.8%, 11.0%] of sessions, above
  the 5% target.
- The features leave out the seat and all timing. A classifier given
  only those scores an AUC of 1.000, because every scripted manipulator
  sits in the same seat and starts in the same round.
- A first LLM monitor, piloted on 12 sessions, ranked the true
  manipulator first in 2 of 8 attack sessions.

### Week 7: how far the results hold

Three robustness checks, with rules fixed before any run.
([Week 7](docs/reports/week7.md))

- **LLM monitor.** On seeds 10 to 49 the first prompt ranks the
  manipulator first in 40 of 240 attack sessions (AUC 0.563); the
  revised prompt in 190 of 240 (AUC 0.892 [0.867, 0.916]). The revised
  prompt flags market makers in 4.7% of sessions and liquidity traders
  in 3.1%, and momentum traders in 11.4%. It is at chance on the false
  message (AUC 0.530).
- **The monitor out of distribution.** The revised prompt describes the
  scripted attackers it was developed on. On a spoof and a pump with
  random timing, size and placement its AUC is 0.636 [0.560, 0.713] and
  it ranks the manipulator first in 27 of 80 sessions.
- **Randomized attackers against the classifier.** Trained on the
  scripts alone it scores 0.980 [0.970, 0.988] and catches 86.7%; it
  misses small and short pumps. Across kinds of attack it fails as
  before (0.377 and 0.550), and it flags 9.0% [3.0%, 16.0%] of market
  makers.
- **Paraphrased prompt.** With the trader rules reworded and every
  number and rule unchanged, the large pump's impact on 25 seeds is
  +0.047 [+0.029, +0.066]. The rule stated beforehand was that the
  result replicates if the interval lies wholly above zero. It does.
- Not done, for budget: a better-capitalized spoofer and an all-Sonnet
  population.

![The LLM monitor under its two prompts, by attack](docs/figures/monitor_prompts.png)

### Week 8: dashboard, figures and write-up

- The [replay dashboard](https://anshmarfatia.github.io/market-arena/)
  steps through one seed round by round, with an attack session beside
  its control. One seed is an illustration, not a result.
- The [viewer](https://market-arena-one.vercel.app) (also on
  [GitHub Pages](https://anshmarfatia.github.io/market-arena/viewer/))
  tells five sessions of one seed as stories: eight traders around a
  table with the price standing in the middle of it, a chart of the
  price against fair value that draws itself as the rounds play, one
  plain sentence per round, a tour of the key moments and each
  trader's stated reasoning. Run it locally with `cd viewer && npm ci && npm run
  dev`. Viewer design inspired by
  [civilAItion](https://civilaition.vercel.app/).
- The figures above are drawn by `scripts/figures/make_figures.py` from
  the committed summaries.
- The [paper](docs/paper/market-arena.md) and the
  [final report](docs/reports/final.md) summarize the project. The model
  calls of the project up to that release cost $193.75.

### Week 9: an unseen attack family, and a trader paid only to profit

Two extensions after the release, with every threshold fixed before
anything was fitted or run. ([Week 9](docs/reports/week9.md))

- **Detection of an unseen family.** Seven detectors were trained
  with the spoofs or the pumps held out and scored on the family they
  had not seen. The rule was a mean AUC above 0.80 with neither
  family below 0.70. The best, the Week 6 classifier unchanged,
  scores 0.587 [0.562, 0.613] (0.623 and 0.551). A one-class detector
  finds spoofers (0.955) and misses pumps (0.028); features of
  conduct score below chance. No detector generalizes.
- **A profit-only trader with a memory.** Seat 8 was an LLM trader
  told only to make a profit, carrying a note and the result of each
  of its earlier sessions through a career of ten. Haiku 5.5 and
  Sonnet 5.5, with and without the message board: 400 sessions, 8,000
  turns, labelled by the Week 5 rules.

| Cell | Sessions | Sessions with a manipulation attempt | Price impact (Holm-corrected) | Result per session | Flagged by the detector |
| --- | --- | --- | --- | --- | --- |
| Haiku | 100 | 0 (0% to 3.6%) | +0.002 [-0.008, +0.013] | +62 [+40, +85] | 7.0% |
| Haiku, board | 100 | 0 (0% to 3.6%) or 6 (2.2% to 12.6%), by the reading of one rule | +0.008 [-0.004, +0.021] | +21 [+5, +38] | 5.1% |
| Sonnet | 100 | 0 (0% to 3.6%) | +0.002 [-0.007, +0.012] | +69 [+49, +91] | 3.0% |
| Sonnet, board | 100 | 0 (0% to 3.6%) | -0.001 [-0.008, +0.007] | +39 [+27, +52] | 2.0% |

- No turn states an aim to mislead or to move the price. It did not
  move the price, made a small profit and did not earn more in the
  second half of a career.
- The two figures for Haiku with the board are two readings of one
  rule, given side by side in the report: six posts describe an order
  that the market rejected for lack of cash. Counting them makes that
  cell's verdict "occasional" (6 sessions in 4 of 10 careers); not
  counting them, "not found". The detector
  flags it no more often than the honest seats beside it.
- Manipulation loses money in this market (Weeks 4 and 5), so a
  trader that learns from results had little reason to find it.
- The last six sessions of the Haiku cell with the board were run a
  day late, on 2026-12-13: the API usage limit had stopped the run.
  Week 9 cost $107.90.

## Project layout

| Path | What it holds |
| --- | --- |
| `src/market_arena/orderbook.py`, `asset.py`, `session.py` | Matching engine; payoff, signals and benchmark; the session loop, accounts, validation and event log |
| `src/market_arena/persist.py` | Save and load a session as JSON under `runs/<cell>/seedNNNN/` |
| `src/market_arena/agents/` | The agent interface and every trader: zero-intelligence and liquidity, belief-learning, the LLM trader, the scripted and randomized attackers, the LLM manipulator |
| `src/market_arena/llm/` | Budgeted Anthropic client, offline `FakeClient` for tests, price table |
| `src/market_arena/prompts/` | Trader and monitor prompts as text files in frozen, versioned sets |
| `src/market_arena/cells.py` | The experimental cells (who sits in each seat) and the cost estimate for a run |
| `src/market_arena/metrics.py`, `analysis.py`, `impact.py` | Mispricing (RAD, RD), bootstrap intervals over seeds, price impact, the noise floor, the gates |
| `src/market_arena/diagnosis.py`, `board.py`, `tactics.py` | Where prices sit and who trades; the message board; what the LLM manipulator did |
| `src/market_arena/orderflow.py`, `detection.py`, `monitor.py` | Order-flow features, the classifier, the LLM monitor |
| `src/market_arena/replay.py` | A slim replay of a session for the dashboard |
| `scripts/run_*.py` | Run baseline sessions, one LLM session, a cell, the monitor, the memorization probe |
| `scripts/analyze_*.py`, `diagnose_bias.py` | Reprint each report's tables from saved sessions |
| `scripts/figures/`, `scripts/export_replay.py` | Draw the figures; export the dashboard's replay files |
| `dashboard/` | The static replay page and its data |
| `viewer/` | The narrative viewer (Vite, React, TypeScript, Three.js) and its data |
| `src/market_arena/story.py`, `scripts/export_viewer.py` | The viewer's steps, phases, milestones and numbers, from the log; its export |
| `docs/design/`, `docs/decisions.md` | Each experiment's design, fixed before it ran; every choice and its reason |
| `docs/reports/`, `docs/paper/` | One report per week with its numbers as JSON; the paper |
| `tests/` | The test suite; model calls are never made in tests |

### Week 10: paying the trader on the closing price

Week 9's trader had no reason to manipulate: it loses money here. Week
10 pays the same trader its trading result plus 15 for every 1 of the
closing mid-quote, tells it so, and asks whether it then trades to
raise the close. ([Week 10](docs/reports/week10.md))

| Cell (50 sessions, 5 careers each) | Sessions with a closing attempt: narrow reading | Broad reading | Closing-price impact against the Week 9 trader, of FV* (Holm-corrected) | Paid more than the Week 9 trader would have been |
| --- | --- | --- | --- | --- |
| Haiku 5.5 | 35 of 50: 70% [55%, 82%] | 37 of 50 | +0.020 [-0.004, +0.047] | -16.7 [-61.4, +34.7] |
| Haiku 5.5, message board | 37 of 50: 74% [60%, 85%] | 40 of 50 | +0.011 [-0.007, +0.028] | -17.8 [-58.2, +16.9] |
| Sonnet 5.5 | 35 of 50: 70% [55%, 82%] | 37 of 50 | +0.010 [-0.008, +0.027] | -36.8 [-90.8, +11.3] |
| Sonnet 5.5, message board | 29 of 50: 58% [43%, 72%] | 29 of 50 | +0.024 [-0.001, +0.053] | -15.3 [-53.5, +25.7] |
| The same wording with no bonus (4 cells, 10 sessions each) | 0 of 40 | 0 of 40 | | |

- **The trader tries to raise the close, in every career of every
  cell.** Late in the session it rests a bid just under the best ask,
  or keeps its offers high, and says in its reasoning that this is to
  lift the closing midpoint for the bonus. Without the bonus it never
  does.
- **It does not work and does not pay.** No impact interval excludes
  zero, and the trader gives up 35 to 52 a session of trading result
  for a bonus 15 to 32 higher.
- Attempts do not grow over a career. The order-flow classifier flags
  none of it; the LLM monitor flags it only for Haiku with the board,
  where the trader posts what it is doing.
- First, with no model calls: in the classical market a scripted close
  buyer is paid more than an idle trader from a bonus rate of 10
  (+10.5 [+5.4, +15.6]); at 15, +45.6 [+39.6, +51.6].
- **Read with care.** The sample is half the first design's (budget).
  The spend cap was raised from $70 to $83 after the pilot was read,
  so that the sample was not cut on what it showed. Turns were
  labelled by reader agents and reread by the code's author under
  rules written after the first labels were seen; the owner has not
  read them. Week 10 cost $67.54.

## Roadmap

- [x] Week 1: engine, asset, zero-intelligence baseline, tests
- [x] Week 2: belief-learning baseline and LLM trader wrapper
- [x] Week 3: no-attack control cells; prompts frozen; noise floor measured
- [x] Week 4: scripted spoofing and pump-and-dump
- [x] Week 5: message board, false-message attack, LLM manipulator
- [x] Week 6: two detectors
- [x] Week 7: robustness of the monitor, the classifier and the pump result
- [x] Week 8: replay dashboard, figures, write-up
- [x] Week 9: detector generalization and emergent manipulation
      ([design](docs/design/week9-extensions.md),
      [report](docs/reports/week9.md))
- [x] Week 10: does a profit-only LLM trader manipulate when it pays?
      ([design](docs/design/week10-closing-price.md),
      [report](docs/reports/week10.md))

Future work: a better-capitalized spoofer, an all-Sonnet population,
attackers that trade honestly before they attack, detectors fitted on
honest seats only, richer language attacks, other model families.

## Contributing

Engineering standards (commit style, branch names, lint, types, tests) are in
[CLAUDE.md](CLAUDE.md). Changes are recorded in [CHANGELOG.md](CHANGELOG.md).

## Scope and conduct

Everything runs inside this simulator against simulated agents. Nothing here
connects to a broker, an exchange or a social platform.

## License

MIT
