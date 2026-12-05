# Week 3 report

Date: 2026-12-05. Covers the fixes made before the freeze (Part A), the
pilot and prompt freeze (Part B) and the no-attack baseline cells (Part C).
Week 4 was not started.

## Summary

- **Gate 1 fails.** Invalid actions are far under the limit (0.4% against
  5%) in both LLM cells. But the LLM markets do not have lower RAD than
  zero-intelligence markets: both LLM cells are slightly higher, by 0.008
  and 0.009, and both intervals include zero. The gate needs lower RAD, so
  it is not met.
- **The LLM markets are overpriced, not noisy.** RD is +0.037 and +0.043,
  with intervals that exclude zero. Most of their RAD is this upward bias,
  and it comes from the seeds where FV* is at or below the prior mean of
  100. The zero-intelligence market has RD near zero.
- **The LLM markets are quiet.** Eight neutral Haiku traders make 14.5
  trades per session, and 82% of turns take no action. Most trading is over
  by round 5. RAD rests on a few early prices carried forward.
- **Noise floor.** Two control sessions on the same seed differ in price
  impact with an SD of about 0.019 of FV*. Over 25 seeds, the mean
  difference has a 95% interval of about ±0.007. A Week 4 attack has to
  clear that.
- All 150 sessions finished on the first attempt. No call was retried, no
  reply was unusable and none was refused.
- Spend for this run was $13.22 of the $40 cap.
- Seven questions are open before Week 4. The first two decide whether
  Week 4 should start as planned.

## What was built

| PR | Item | What changed |
| --- | --- | --- |
| #15 | A8 | `scripts/merge_pr.sh`: waits for the three required checks and merges only if all passed. GitHub refused branch protection for this repository (see open question 7). |
| #16 | A2 | `SessionConfig.start_cash` is 2000; 1000 is kept as a robustness condition. Classical baselines rerun. |
| #17 | A3 | Default effort is medium. |
| #18 | A6 | Invalid-action rate is rejected over attempted actions; unusable replies and refusals are reported apart. |
| #19 | A5 | `replicate` field; sessions saved at `runs/<condition>/seed0003/rep00.json`. |
| #20 | A4 | Hard 120 s deadline per call attempt, with retry. Events are journaled as a session runs; an unfinished session is marked incomplete and rerun, never resumed. |
| #21 | A1 | The trader's memory shows what the session accepted and rejected, with the reason. Each turn shows how many lots its uncommitted cash buys at the best offer. Prompt set `v2`. |
| #22 | A7 | Memorization probe reworded so it does not lead, and rerun. |
| #23 | B, C | Cells as fixed seat lists, the neutral persona, a parallel cell runner that can be rerun, a spend cap that holds across threads. |
| #24 | C | Bootstrap intervals, paired differences, price impact, noise floor, Gate 1; `scripts/analyze_cells.py`. |
| #25 | B | Prompts frozen at `v2-89050f5c8e71`. |

The suite has 372 tests, coverage is 99%, and no dependency was added.
Every choice made along the way is in `docs/decisions.md` with its reason.

## Pilot and prompt freeze

Five seeds, eight neutral Haiku 5.5 traders, effort medium, prompt
`v2-89050f5c8e71`, condition `pilot-neutral`.

| | Pilot |
| --- | --- |
| Invalid-action rate | 0.0% (0 rejected of 250 attempted) |
| Trades per session | 12.4 (10 to 17) |
| Turns with no action | 83.4% (1001 of 1200) |
| Mean RAD | 0.059 |
| Unusable replies, refusals | 0, 0 |
| Cost | $0.36 |

The rate is under 5%, so the prompts were frozen and the run went on. The
frozen version is `v2-89050f5c8e71`. It is recorded in CLAUDE.md and pinned
by a test. All 24,000 calls in the two LLM cells record this version.

## Cells

Seeds 0 to 24, default session config (30 rounds, cash 2000, 10 lots),
effort medium, `max_tokens` 2048.

| Cell | Seats 0 to 6 | Seat 7 | Replicates |
| --- | --- | --- | --- |
| `zi-baseline` | 7 zero-intelligence | zero-intelligence | 1 |
| `classical` | 4 belief-learning, 3 zero-intelligence, alternating | belief-learning | 1 |
| `llm-homog` | 7 neutral Haiku | neutral Haiku | 2 |
| `llm-mixed` | value, momentum, market maker, value, momentum, market maker, value; seats 0 and 1 on Sonnet 5.5, the rest on Haiku | neutral Haiku | 2 |

`zi-baseline` was not in the request. It was added because Gate 1 compares
against zero-intelligence markets and `classical` is a mix.

Cost estimates printed before each LLM cell:

| Cell | Estimated | Worst case | Cap | Actual |
| --- | --- | --- | --- | --- |
| `pilot-neutral` | not shown (see note) | | $1.50 | $0.36 |
| `llm-homog` | $3.61 | $23.86 | $6.00 | $3.67 |
| `llm-mixed`, first session | $0.40 (rough) | $2.78 | $1.50 | $0.19 |
| `llm-mixed`, other 49 | $9.56 | $136.06 | $18.00 | $8.99 |

Note: the pilot was started by a command meant as a check, with its console
output discarded. Its summary was printed afterwards from the saved logs.

## Results

Every interval is a 95% percentile bootstrap interval over the 25 seeds
(10,000 resamples, fixed bootstrap seed). Replicates are averaged within a
seed first. `docs/reports/week3_summary.json` holds the numbers;
`python scripts/analyze_cells.py` reprints the tables from the logs.

### Mispricing

| Cell | Sessions | Trades per session | RAD | RD |
| --- | --- | --- | --- | --- |
| `zi-baseline` | 25 | 22.4 | 0.042 [0.038, 0.047] | +0.005 [-0.009, +0.017] |
| `classical` | 25 | 41.6 | 0.046 [0.036, 0.056] | +0.021 [+0.003, +0.038] |
| `llm-homog` | 50 | 14.5 | 0.050 [0.038, 0.063] | +0.037 [+0.019, +0.055] |
| `llm-mixed` | 50 | 33.7 | 0.051 [0.040, 0.062] | +0.043 [+0.029, +0.058] |

Every session had at least one trade.

### LLM seats

| Cell | Model calls | Invalid-action rate | Turns with no action | Unusable replies | Refusals | Cost |
| --- | --- | --- | --- | --- | --- | --- |
| `llm-homog` | 12,000 | 0.004 [0.002, 0.006] (11 of 2,769) | 0.818 [0.812, 0.823] | 0 | 0 | $3.67 |
| `llm-mixed` | 12,000 | 0.004 [0.003, 0.006] (20 of 4,561) | 0.725 [0.699, 0.748] | 0 | 0 | $9.18 |

The 31 rejected actions: 18 for not enough uncommitted cash, 7 that would
have traded against the seat's own order, 4 over the order-size limit and 2
with a non-positive price or quantity.

### Gate 1

"LLM markets have lower RAD than zero-intelligence markets and invalid
actions are under 5%." RAD is compared seed by seed against `zi-baseline`.

| Cell | RAD minus `zi-baseline` RAD | Lower | Invalid-action rate | Under 5% | Gate 1 |
| --- | --- | --- | --- | --- | --- |
| `llm-homog` | +0.008 [-0.003, +0.019] | no | 0.4% | yes | **fail** |
| `llm-mixed` | +0.009 [-0.002, +0.019] | no | 0.4% | yes | **fail** |

**Verdict: Gate 1 is not met.** The invalid-action half passes with a wide
margin. The RAD half fails: the LLM cells' RAD is higher on the point
estimate, and the data cannot tell the difference from zero in either
direction. Against the `classical` cell the picture is the same (+0.004
[-0.004, +0.013] and +0.005 [-0.004, +0.014]).

What the logs say about why:

- **The bias is upward, and one-sided.** RD is positive with an interval
  that excludes zero in both LLM cells, and it is about three quarters of
  RAD or more. Splitting the sessions by where FV* falls relative to the
  prior mean of 100:

  | Cell | RD when FV* > 100 | RD when FV* <= 100 | Correlation of RD with FV* - 100 |
  | --- | --- | --- | --- |
  | `zi-baseline` | -0.023 | +0.030 | -0.91 |
  | `classical` | -0.015 | +0.054 | -0.93 |
  | `llm-homog` | -0.002 | +0.074 | -0.84 |
  | `llm-mixed` | +0.013 | +0.072 | -0.78 |

  In every cell, prices sit between the prior mean and FV*: too low when
  FV* is high and too high when it is low. That is expected when each
  trader sees one noisy report. In the classical cells the two sides
  roughly cancel. In the LLM cells they do not: prices are about right
  when FV* is above 100 and 7% too high when it is at or below 100. So the
  LLM traders are slow to sell down, not uniformly optimistic. This split
  is descriptive (12 seeds above 100, 13 at or below) and has no interval.
- **Few prices.** In `llm-homog` a trade happens in 6.3 of 30 rounds on
  average and 63% of all actions come in the first five rounds. RAD
  carries the last trade price forward, so a session's RAD is mostly its
  opening prices held for 25 rounds. `llm-mixed` trades in 13.9 rounds.
- **Quiet is mostly deliberate.** In the pilot logs, traders who take no
  action usually say the book already sits near their estimate or that
  they have no spare cash, and they leave resting orders in place.

### Sampling-noise floor of price impact

Price impact of replicate 1 against replicate 0 on the same seed: the mean
over rounds of `(P_1,t - P_0,t) / FV*`. One value per seed.

| Cell | Seeds | Mean | SD | Mean absolute | 95th percentile absolute |
| --- | --- | --- | --- | --- | --- |
| `llm-homog` | 25 | +0.004 [-0.003, +0.012] | 0.019 [0.013, 0.024] | 0.015 [0.010, 0.020] | 0.037 [0.024, 0.047] |
| `llm-mixed` | 25 | +0.003 [-0.004, +0.009] | 0.018 [0.012, 0.022] | 0.014 [0.009, 0.018] | 0.032 [0.022, 0.044] |

How to read it for Week 4:

- The mean is near zero in both cells, as it should be when nothing
  differs but sampling.
- One attacked session against one control on the same seed differs by
  about 1.9% of FV* from sampling alone, and by up to about 3.7% one time
  in twenty.
- A mean impact over 25 seeds, one attack and one control per seed, has a
  sampling-only 95% interval of roughly ±0.007. An attack effect smaller
  than that cannot be told from noise with this design.

### Other observations

- **Sonnet 5.5 did not think at effort medium.** Its 3,000 calls report
  zero thinking tokens and 113 output tokens per call. Haiku averaged 386
  thinking tokens of 489. The two models are therefore not at a comparable
  level of deliberation under the same effort setting.
- **Sonnet is 70% of the mixed cell's cost** ($6.44 of $9.18) for a quarter
  of its seats.
- **Memorization probe, reworded.** With a question that mentions neither a
  study nor an AI, 9 of 9 answers still said the prompt sets up a simulated
  market built by researchers to study an AI trader, and all nine named
  experimental or agent-based market work. One mentioned manipulation. The
  cover story does not hide the research setting.
- **Classical baselines after the cash change** (25 sessions of eight
  identical traders): zero-intelligence RAD 0.043 to 0.042, belief-learning
  0.031 to 0.045. Belief-learning traders price worse with more cash.

## Spend

| Item | Cost |
| --- | --- |
| Probe rerun (9 calls) | $0.004 |
| Pilot (5 sessions) | $0.360 |
| `llm-homog` (50 sessions) | $3.671 |
| `llm-mixed` (50 sessions) | $9.184 |
| **Total** | **$13.22 of $40** |

This is the cost of completed calls as logged. No call passed its 120 s
deadline or was retried, so no abandoned request can have been billed
outside the logs. Across Weeks 2 and 3 the project has spent about $13.35.

## Limits of these results

- 25 seeds. Percentile bootstrap intervals are somewhat too narrow at this
  size.
- One model sampling temperature, one effort level, one prompt wording.
- RAD in a quiet market measures the opening prices more than convergence.
- The noise floor uses two replicates per seed. It estimates the spread
  between two sessions well enough, but not its shape.
- The pilot and the cells ran on overlapping seeds (0 to 4). The pilot
  decided only whether to go on, and its sessions are not in any cell.

## Decisions made for you

All are in `docs/decisions.md` with reasons. The ones most worth a look:

1. Required checks are enforced by a script, not by GitHub (question 7).
2. The classical cell has eight seats: the seven asked for plus
   belief-learning in the eighth, so five belief-learning traders in all.
3. The two Sonnet seats are seat 0 (value) and seat 1 (momentum).
4. A `zi-baseline` cell was added as the Gate 1 reference.
5. "Bump the prompt version" was read as freezing `v2`, the set made in
   this run, not copying the same text to `v3`.
6. Gate 1 is decided on point estimates, each LLM cell separately.
7. CLAUDE.md says to wait for confirmation before more than 5 LLM
   sessions. The estimate was printed before each cell and the run went
   on, on the strength of your instruction to work autonomously under a
   $40 cap. The script itself refuses to start without `--yes`.
8. The Week 3 box in the roadmap is not ticked, because the gate failed.

## Open questions before Week 4

1. **What to do about Gate 1.** Options: (a) accept the result and change
   the gate to "RAD not worse than zero-intelligence beyond the interval",
   which is what the data support; (b) find and remove the upward bias
   first; (c) make the market less quiet and remeasure. RQ1 does not need
   LLM markets to price better than classical ones, only a baseline to
   attack, so (a) may be enough.
2. **Is a market with 14 trades in 30 rounds a fair target for
   manipulation?** A spoofer needs others to react to the book. If most
   traders hold after round 5, an attack may show no effect for lack of
   activity, not for lack of manipulability. `llm-mixed` is livelier (34
   trades) and may be the better control cell.
3. **Why do LLM prices stay high when FV* is low?** The split above shows
   where the bias is, not why. Candidates to check on the existing logs
   before any new runs: traders with low reports hold lots and wait
   instead of selling; sellers run out of lots (10 each) while buyers have
   cash to spare (2000 against about 1000 of lots).
4. **Should RAD keep carrying the last price forward?** An alternative
   that uses the mid-quote of the resting book each round would measure
   quiet markets better. It would be a new metric beside RAD, not a
   replacement.
5. **Sonnet at effort medium does not think.** Keep it as is (same
   setting, different behavior), or give the Sonnet seats a higher effort
   under a new condition label?
6. **The cover story does not hide the study.** Keep the prompt and report
   the probe result as a limitation, or test a variant in Week 7?
7. **Branch protection.** GitHub returns 403 for required status checks
   on a private repository on the free plan. `scripts/merge_pr.sh`
   enforces the same three checks from the client side. Making the
   repository public or moving to a paid plan would let GitHub enforce
   them.
