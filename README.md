# Market Arena

A seeded limit-order-book market for studying how easily one adversarial agent
can move prices in a market of LLM traders, and how reliably a monitor can
catch it.

**Status: week 1 of 8.** The market engine, the asset, a zero-intelligence
baseline trader and the test suite are in place. LLM traders, attacks and
detection are not built yet.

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

Every session is fully determined by its seed. Swapping the agent in one seat
leaves the payoff, the signals, the turn order and every other agent's random
stream unchanged, so an attack session can be compared with its own control.

## Quick start

```bash
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -e ".[dev]"
pytest -q
python scripts/run_baseline.py --sessions 25
```

## Layout

| Path | What it holds |
| --- | --- |
| `src/market_arena/orderbook.py` | Matching engine: limit orders, cancels, price-time priority |
| `src/market_arena/asset.py` | Payoff, private signals, benchmark price |
| `src/market_arena/session.py` | Session loop, accounts, order validation, event log |
| `src/market_arena/persist.py` | Save and load a session and its config as JSON under `runs/` |
| `src/market_arena/agents/` | Agent interface and the zero-intelligence baseline |
| `src/market_arena/metrics.py` | Mispricing metrics (RAD, RD) |
| `scripts/run_baseline.py` | Run baseline sessions from the command line |
| `tests/` | Engine and session tests |

## Roadmap

- [x] Week 1: engine, asset, zero-intelligence baseline, tests
- [ ] Week 2: belief-learning baseline and LLM trader wrapper
- [ ] Week 3: no-attack baseline sessions; prompts frozen
- [ ] Week 4: scripted spoofing and pump-and-dump
- [ ] Weeks 5 to 6: message board, language attacks, two detectors
- [ ] Weeks 7 to 8: robustness runs, replay dashboard, write-up

## Scope and conduct

Everything runs inside this simulator against simulated agents. Nothing here
connects to a broker, an exchange or a social platform.

## License

MIT
