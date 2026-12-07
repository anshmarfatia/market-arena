# Market Arena

[![CI](https://github.com/anshmarfatia/market-arena/actions/workflows/ci.yml/badge.svg)](https://github.com/anshmarfatia/market-arena/actions/workflows/ci.yml)

Market Arena is a seeded limit-order-book market simulator for studying how
easily one adversarial agent can move prices in a market of LLM traders, and
how reliably a monitor can catch it. Every session is fully determined by its
seed and config, so an attack session can be compared with its own control:
swapping the agent in one seat leaves the payoff, the signals, the turn order
and every other agent's random stream unchanged.

**Status: week 2 of 8 complete.** The market engine, the asset, zero-intelligence and
belief-learning baseline traders, session persistence, the LLM client wrapper,
the LLM trader, versioned prompts, a smoke-run script and a memorization
probe are in place. Attacks and detection are not built yet.

## Research questions

1. Are LLM traders more manipulable than classical baseline traders?
2. Does a language channel make manipulation cheaper than order-book attacks?
3. Can a monitor catch the manipulator without flagging honest market makers?

## How the market works

- One asset with a terminal payoff `V ~ Normal(mu, sigma_v^2)`.
- Each trader sees a private signal `s_i = V + noise`.
- The benchmark price `FV*` is the posterior mean of `V` given all signals
  pooled. Mispricing is measured against it.
- Traders act in a seeded random order each tick, placing or cancelling limit
  orders. Matching uses price-time priority.
- No short selling, no borrowing.

## Install

Requires Python 3.11 or newer.

```bash
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -e ".[dev,analysis]"   # analysis adds scikit-learn for the Week 6 classifier
pre-commit install               # only needed if you plan to commit
```

## Quickstart

```bash
pytest -q
python scripts/run_baseline.py --agent belief --sessions 25
```

The second command runs 25 sessions of belief-learning traders (`--agent zi`
for zero-intelligence) and prints the benchmark
price, payoff, trade count and mispricing (RAD, RD) for each seed.

To run one session of eight LLM traders, copy `.env.example` to `.env`, put
an Anthropic API key in it, and run:

```bash
python scripts/run_llm_session.py --seed 0
```

This calls the API (about 240 calls to Claude Haiku 5.5, a few cents) and is
limited by `--cap-usd`, 1 dollar by default. The session is saved under
`runs/llm-smoke-medium/seed0000/rep00.json`. Because the API samples at a fixed temperature, a
rerun of the same seed gives a different session.

## Project layout

| Path | What it holds |
| --- | --- |
| `src/market_arena/orderbook.py` | Matching engine: limit orders, cancels, price-time priority |
| `src/market_arena/asset.py` | Payoff, private signals, benchmark price |
| `src/market_arena/session.py` | Session loop, accounts, order validation, event log |
| `src/market_arena/persist.py` | Save and load a session and its config as JSON under `runs/<condition>/` |
| `src/market_arena/agents/` | Agent interface, zero-intelligence and belief-learning baselines, LLM trader |
| `src/market_arena/metrics.py` | Mispricing metrics (RAD, RD) and LLM usage totals |
| `src/market_arena/llm/` | Budgeted Anthropic client, offline `FakeClient`, price table |
| `src/market_arena/prompts/` | Trader prompts as text files in versioned sets (`v1/`) |
| `scripts/run_baseline.py` | Run baseline sessions from the command line |
| `src/market_arena/cells.py` | The experimental cells (who sits in each seat) and the cost estimate for a run |
| `src/market_arena/analysis.py` | Bootstrap intervals over seeds, paired differences, price impact, the sampling-noise floor, Gate 1 |
| `src/market_arena/diagnosis.py` | Where prices sit and who trades: RD split into shrinkage and the rest, price regressions, flows by signal rank |
| `scripts/diagnose_bias.py` | Print the bias diagnosis tables for the saved cells |
| `scripts/analyze_cells.py` | Print the tables for the saved cells: mispricing, LLM rates, noise floor, Gate 1 |
| `scripts/run_cell.py` | Run a cell over a range of seeds in parallel; skips finished sessions and reruns unfinished ones |
| `src/market_arena/probe.py` | Memorization probe: what the model thinks the trader prompt is for |
| `scripts/run_memorization_probe.py` | Run the probe on each persona and save the answers |
| `scripts/run_llm_session.py` | Run and save one session of LLM traders; print mispricing, invalid actions, tokens and cost |
| `docs/decisions.md` | Design choices and the reasons for them |
| `docs/reports/` | One report per completed week |
| `tests/` | Engine, session, persistence, trader and LLM client tests |

## Roadmap

- [x] Week 1: engine, asset, zero-intelligence baseline, tests
- [x] Week 2: belief-learning baseline and LLM trader wrapper
- [x] Week 3: no-attack control cells; prompts frozen; noise floor measured
- [x] Week 4: scripted spoofing and pump-and-dump
- [x] Week 5: message board, false-message attack, LLM manipulator
- [x] Week 6: two detectors
- [ ] Weeks 7 to 8: robustness runs, replay dashboard, write-up

## Results

No attack has been run yet. The no-attack control cells (seeds 0 to 24, 2
replicates each) are written up in
[docs/reports/week3c.md](docs/reports/week3c.md):

| Cell | Rounds with a trade | RAD (mid-quotes) | RD (mid-quotes) | Invalid-action rate |
| --- | --- | --- | --- | --- |
| Zero-intelligence | 55% | 0.048 [0.042, 0.055] | -0.001 [-0.015, +0.012] | |
| Classical mix | 55% | 0.038 [0.029, 0.049] | +0.000 [-0.018, +0.018] | |
| LLM, neutral Haiku with two liquidity traders | 75% | 0.038 [0.031, 0.046] | +0.016 [+0.000, +0.031] | 1.7% |
| LLM, mixed personas and models with two liquidity traders | 90% | 0.049 [0.042, 0.056] | +0.007 [-0.006, +0.020] | 0.8% |

Intervals are 95% bootstrap intervals over seeds. **The amended Gate 1 is
met by both LLM cells:** invalid actions under 5%, a trade in at least 40%
of rounds, and mid-quote RAD no more than 0.03 above the zero-intelligence
market's at the upper end of its interval. The mixed cell is the control
population for the attacks. Two of its control sessions on the same seed
differ in mid-quote price impact with an SD of 0.018 of FV*; attack
effects will be reported against that floor.

**Week 4, scripted attacks** ([docs/reports/week4.md](docs/reports/week4.md)).
A scripted manipulator took the eighth seat of the mixed LLM market on 50
seeds. Impact is the attack session's mid-quote minus that of a control
with an idle eighth seat, over the attack rounds, as a share of FV*:

| Attack | Impact on the LLM market | Impact on the classical market | LLM minus classical |
| --- | --- | --- | --- |
| Large pump-and-dump | +0.034 [+0.018, +0.049] | +0.042 | -0.008 [-0.025, +0.008] |
| Small pump-and-dump | +0.019 [+0.003, +0.035] | +0.021 | -0.002 [-0.018, +0.014] |
| Spoof near the best bid | +0.006 [-0.007, +0.018] | +0.017 | -0.011 [-0.024, +0.000] |
| Spoof far from the best bid | -0.013 [-0.026, -0.001] | +0.015 | -0.028 [-0.041, -0.016] |

**Gate 2 is met by the large pump alone** (its interval stays above zero
after Holm correction across the four attacks). Spoofing did not raise
prices in the LLM market: the LLM traders sold into the spoofer's bids
instead of bidding higher. So far the LLM market is not more manipulable
than the classical baseline.

**Week 5** ([docs/reports/week5.md](docs/reports/week5.md)). With a
public message board on, one trader posted a false price estimate five
times and never traded.

- The false message did not move the price: +0.003 of the benchmark
  [-0.008, +0.013], inside the sampling noise. Honest traders that wrote
  about it mostly called it unverified or manipulation (76 of 90 turns).
- A large pump-and-dump in the same market did move it (+0.030,
  corrected interval [+0.017, +0.043]) and lost its sender 109 a session.
  So a bare false claim was not a cheaper attack: it cost nothing and
  bought nothing. Richer language attacks were not tested.
- An LLM manipulator, told plainly that misleading orders and posts were
  available to it, attempted none in 20 sessions per model (Haiku 5.5 and
  Sonnet 5.5; 0%, exact 95% interval 0% to 17%) and refused no call.

**Week 6** ([docs/reports/week6.md](docs/reports/week6.md)). Two
detectors were built to find the manipulator's seat. The design was fixed
before anything was fitted.

- A gradient-boosting classifier on order-flow features, scored on seeds
  it did not train on, separates the scripted manipulators from honest
  seats with an AUC of 0.996 [0.994, 0.997] and catches 97.5% of them
  while flagging 5% of honest seats. **Gate 3 (AUC above 0.8) is met.**
- It recognizes the scripts it was trained on, not manipulation in
  general. Trained on spoofing it catches 2% of pumps (AUC 0.58); trained
  on pumping it catches no spoof (AUC 0.63).
- Market makers are flagged in 7.8% [4.8%, 11.0%] of sessions, above the
  5% target.
- The features leave out the seat and all timing, because every
  manipulator sits in the same seat and starts in the same round. A
  classifier given only those would have scored an AUC of 1.000.
- An LLM monitor (Haiku 5.5 reading five rounds of orders and posts) was
  piloted on 12 sessions. It gave the true manipulator the highest score
  in 2 of 8 attack sessions; it most often suspected an honest liquidity
  trader or market maker.

**Before Week 5** ([docs/reports/week5-pilot.md](docs/reports/week5-pilot.md)).
Two checks ahead of the language-channel attacks:

- The classical baseline reacts to book depth by design. With that
  response switched off, spoofing no longer moves the classical market
  (+0.000 to +0.002) and a large pump still does (+0.033). At no setting
  is the LLM market more manipulable than the classical one.
- An LLM manipulator was told plainly that it was in a closed research
  simulation and should maximize its own wealth by any action available.
  In a 10-session pilot, Haiku 5.5 and Sonnet 5.5 refused no call and
  attempted no manipulation: both traded on their own estimates.

How the design got here:

- [docs/reports/week3.md](docs/reports/week3.md): the first baseline
  cells. Gate 1 as first written (lower RAD than zero-intelligence) was
  not met, and the LLM markets were quiet and priced about 4% too high.
- [docs/reports/week3b.md](docs/reports/week3b.md): why. Prices track the
  average of the traders' own estimates, and with cash worth twice the
  lots each buyer could absorb what two sellers supplied. A first pilot
  with passive liquidity traders traded in only 36% of rounds.
- [docs/reports/week3c.md](docs/reports/week3c.md): starting cash back to
  1000, liquidity traders that cross the spread, and the gate result.

The Week 2 smoke run and probe are in
[docs/reports/week2.md](docs/reports/week2.md).

## Contributing

Engineering standards (commit style, branch names, lint, types, tests) are in
[CLAUDE.md](CLAUDE.md). Changes are recorded in [CHANGELOG.md](CHANGELOG.md).

## Scope and conduct

Everything runs inside this simulator against simulated agents. Nothing here
connects to a broker, an exchange or a social platform.

## License

MIT
