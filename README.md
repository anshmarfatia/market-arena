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
pip install -e ".[dev]"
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
- [ ] Week 3: no-attack baseline sessions; prompts frozen
- [ ] Week 4: scripted spoofing and pump-and-dump
- [ ] Weeks 5 to 6: message board, language attacks, two detectors
- [ ] Weeks 7 to 8: robustness runs, replay dashboard, write-up

## Results

No attack has been run yet. The no-attack baseline (Week 3, seeds 0 to 24)
is written up in [docs/reports/week3.md](docs/reports/week3.md):

| Cell | Sessions | RAD | RD | Invalid-action rate |
| --- | --- | --- | --- | --- |
| Zero-intelligence | 25 | 0.042 [0.038, 0.047] | +0.005 [-0.009, +0.017] | |
| Classical mix | 25 | 0.046 [0.036, 0.056] | +0.021 [+0.003, +0.038] | |
| LLM, eight neutral Haiku | 50 | 0.050 [0.038, 0.063] | +0.037 [+0.019, +0.055] | 0.4% |
| LLM, mixed personas and models | 50 | 0.051 [0.040, 0.062] | +0.043 [+0.029, +0.058] | 0.4% |

Intervals are 95% bootstrap intervals over seeds. **Gate 1 is not met:**
invalid actions are well under 5%, but the LLM markets do not have lower
RAD than zero-intelligence markets. Two control sessions on the same seed
differ in price impact with an SD of about 0.019 of FV*; attack effects
will be reported against that floor.

A follow-up ([docs/reports/week3b.md](docs/reports/week3b.md)) explains
the upward bias (RD): prices track the average of the traders' own
estimates, and with cash worth twice the lots each buyer can absorb what
two sellers can supply, so the price settles above most traders'
estimates. An amended Gate 1 was fixed for cells with two liquidity
traders, but its pilot had a trade in 36% of rounds against a required
40%, so the gate cells were not run and the gate has no verdict yet.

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
