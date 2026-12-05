# Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added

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

- **Breaking:** `SessionResult` now carries `config`, `agent_names` (one per
  seat) and a `condition` label, so `save_session(result)` no longer takes
  the config and `load_session` returns just the result. `run_session` takes
  a keyword-only `condition` (default `"unlabeled"`).
- Default save path is now `runs/<condition>/session-seed0003.json`.
- Session log format version is now 2. Version 1 files are refused.
- Existing code brought up to the new standards: docstrings on every public
  module, class and function, named constants in place of magic numbers, and
  full type annotations. No behavior change.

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

[Unreleased]: https://github.com/anshmarfatia/market-arena/compare/v0.1.0...HEAD
[0.1.0]: https://github.com/anshmarfatia/market-arena/releases/tag/v0.1.0
