## What

<!-- The change, in a sentence or two. -->

## Why

<!-- The problem or roadmap task this addresses. -->

## How it was tested

<!-- Commands run and their results; new tests added. -->

## Reviewer notes

<!-- Design choices, trade-offs, or anything to look at closely.
     State the reason for any new dependency. -->

## Checklist

- [ ] `ruff check .`, `ruff format --check .`, `mypy` and `pytest -q` pass
- [ ] Every new behavior has a test; tests are deterministic and offline
- [ ] Determinism preserved (same seed gives the same log)
- [ ] `CHANGELOG.md` updated under Unreleased
- [ ] No secrets, run outputs or large files
