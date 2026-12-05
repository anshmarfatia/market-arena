# Decisions

Design choices made while building, newest last. Each entry says what was
chosen, why, and what would change it. Rules that must not be broken live in
[CLAUDE.md](../CLAUDE.md); this file records the judgement calls underneath
them.

## 2026-12-05: Paired LLM comparisons need a noise floor

**Decision.** Week 3 includes control-versus-control LLM sessions on the same
seeds, and attack impact is always reported against the spread of those pairs.

**Why.** The API fixes the sampling temperature at 1.0, so swapping one seat
is no longer the only difference between an attack session and its control:
every LLM seat also resamples. A paired difference therefore mixes the attack
effect with sampling noise. Control-versus-control pairs measure the noise
alone.

**Open.** How many control pairs per seed are needed is not decided; see the
Week 2 report.
