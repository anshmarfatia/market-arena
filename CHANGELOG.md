# Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added

- `save_session` / `load_session`: write a session and its config to JSON
  under `runs/` and read it back exactly.
- Engineering standards: ruff lint and format rules, mypy strict on `src/`,
  coverage reporting, pre-commit hooks, CI on Python 3.11 and 3.12,
  `.gitattributes`, `.editorconfig` and a pull request template.

### Changed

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
