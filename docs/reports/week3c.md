# Week 3c report

Date: 2026-12-05. Covers the return to a starting cash of 1000 (Part A),
the liquidity trader with urgency (Part B), the two pilots (Part C) and
the amended Gate 1 (Part D). The Week 4 attack proposal (Part E) is in
`docs/design/week4-attacks.md`. Week 4 was not started.

## Summary

- **The amended Gate 1 passes for both populations.** `llm-mixed-liq` and
  `llm-homog-liq` each meet all three conditions on seeds 0 to 24 with 2
  replicates per seed.
- **`llm-mixed-liq` is the main control population** and `llm-homog-liq`
  is the comparison, as instructed. The Week 3 roadmap box is ticked.
- **The markets now keep trading.** A trade happens in 90% of rounds in
  `llm-mixed-liq` and 75% in `llm-homog-liq` (the bar was 40%), and still
  in 88% and 69% of rounds 11 to 30.
- **The upward bias is mostly gone, not all gone.** RD on mid-quotes is
  +0.007 [-0.006, +0.020] for `llm-mixed-liq` and +0.016 [+0.000, +0.031]
  for `llm-homog-liq`, against +0.045 and +0.044 at cash 2000.
- **Noise floor on mid-quotes:** SD 0.018 for `llm-mixed-liq` and 0.014
  for `llm-homog-liq`, over the whole session.
- Both pilots passed their bars before the gate cells ran: 88% and 69% of
  rounds with a trade.
- All 110 LLM sessions finished on the first attempt, with no retried
  call, no unusable reply and no refusal in 19,800 calls.
- Spend for this run was $12.69 of the $40 cap.

## Part A: starting cash 1000

`SessionConfig.start_cash` is 1000 again and the frozen-defaults test pins
it. `zi-baseline` and `classical` were rerun at 1000 on seeds 0 to 24. The
Week 3 cells, which ran at 2000, are kept as robustness cells under
`<cell>-cash2000`; no saved session was deleted.

| cell | prices | RD at 1000 | RD at 2000 | 2000 minus 1000 |
| --- | --- | --- | --- | --- |
| zi-baseline | trades | +0.003 [-0.012, +0.016] | +0.005 [-0.009, +0.017] | +0.002 [+0.001, +0.004] |
| zi-baseline | mid-quotes | -0.001 [-0.015, +0.012] | +0.001 [-0.012, +0.014] | +0.003 [+0.001, +0.004] |
| classical | trades | -0.000 [-0.017, +0.016] | +0.021 [+0.003, +0.038] | +0.021 [+0.015, +0.029] |
| classical | mid-quotes | +0.000 [-0.018, +0.018] | +0.021 [+0.002, +0.039] | +0.021 [+0.014, +0.029] |

At 1000 the `classical` cell has no bias on either price series.

## Part B: the liquidity trader

A liquidity trader is the zero-intelligence trader with `urgency` 5: if
the best quote of another trader is at most 5 price units past its own
estimate, it takes that quote; otherwise it quotes one lot passively as
before. One lot per order, other parameters default. Plain
zero-intelligence keeps urgency 0 and its sessions are unchanged. The
values are frozen in CLAUDE.md and pinned by a test. Over 25 seeded
markets, no liquidity trader traded more than 5 units through its
estimate.

Populations (unchanged from week3b except that seats 2 and 5 now cross):

| seat | `llm-homog-liq` | `llm-mixed-liq` |
| --- | --- | --- |
| 0 | neutral Haiku | value, Sonnet 5.5 |
| 1 | neutral Haiku | momentum, Haiku |
| 2 | liquidity | liquidity |
| 3 | neutral Haiku | value, Sonnet 5.5 |
| 4 | neutral Haiku | momentum, Haiku |
| 5 | liquidity | liquidity |
| 6 | neutral Haiku | market maker, Haiku |
| 7 | neutral Haiku | neutral Haiku |

## Part C: pilots

Seeds 0 to 4, one replicate, cash 1000, effort medium, prompts
`v2-89050f5c8e71`. Each pilot is its own condition. The bar was a trade
in at least 40% of rounds, on the point estimate.

| | `pilot-homog-liq` | `pilot-mixed-liq` |
| --- | --- | --- |
| Rounds with a trade | 68.7% (103 of 150) | 88.0% (132 of 150) |
| Bar of 40% | passed | passed |
| Invalid-action rate | 2.6% (6 of 232) | 1.1% (6 of 560) |
| Trade share, rounds 1 to 10 | 88.0% (44 of 50) | 92.0% (46 of 50) |
| Trade share, rounds 11 to 30 | 59.0% (59 of 100) | 86.0% (86 of 100) |
| Liquidity traders' share of lots traded | 50.2% (123 of 245) | 19.3% (128 of 663) |
| Trades per session | 32.4 | 75.8 |
| Estimated cost, printed first | $0.28 | $0.83 |
| Actual cost | $0.29 | $0.87 |

For comparison, the week3b pilot of the homogeneous population (cash
2000, passive liquidity traders) had a trade in 36.0% of rounds and the
liquidity traders were on one side of 17% of the lots.

## Part D: amended Gate 1

Seeds 0 to 24, 2 replicates per seed, 50 sessions per cell. Intervals are
95% percentile bootstrap intervals over the 25 seeds. The upper bound in
the third condition is the upper end of the two-sided interval.

| cell | invalid-action rate | under 5% | rounds with a trade | at least 40% | mid-quote RAD minus zi-baseline mid-quote RAD | upper bound below 0.03 | amended Gate 1 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| llm-homog-liq | 0.017 [0.012, 0.021] | yes | 0.754 [0.709, 0.799] | yes | -0.009 [-0.015, -0.003] | yes | PASS |
| llm-mixed-liq | 0.008 [0.005, 0.011] | yes | 0.905 [0.876, 0.932] | yes | +0.001 [-0.006, +0.007] | yes | PASS |

**Both cells pass.** For `llm-homog-liq` the whole interval of the
mid-quote RAD difference is below zero: its quotes sit closer to FV* than
the zero-intelligence market's. For `llm-mixed-liq` the difference is
+0.001 with an upper bound of +0.007.

### Activity

| cell | sessions | trades per session | sessions with no trade | rounds with a trade | in rounds 1 to 10 | in rounds 11 on | liquidity traders' share of lots traded |
| --- | --- | --- | --- | --- | --- | --- | --- |
| zi-baseline | 25 (25 seeds) | 20.8 | 0 | 0.545 [0.501, 0.591] | 0.572 [0.508, 0.636] | 0.532 [0.488, 0.578] | 0.000 [0.000, 0.000] |
| classical | 25 (25 seeds) | 31.0 | 0 | 0.553 [0.523, 0.585] | 0.980 [0.956, 1.000] | 0.340 [0.296, 0.386] | 0.000 [0.000, 0.000] |
| llm-homog-liq | 50 (25 seeds) | 36.6 | 0 | 0.754 [0.709, 0.799] | 0.882 [0.846, 0.914] | 0.690 [0.627, 0.751] | 0.484 [0.454, 0.513] |
| llm-mixed-liq | 50 (25 seeds) | 77.1 | 0 | 0.905 [0.876, 0.932] | 0.966 [0.950, 0.982] | 0.875 [0.830, 0.915] | 0.181 [0.165, 0.199] |

### Mispricing

| cell | RAD (trades) | RAD (mid-quotes) | RD (trades) | RD (mid-quotes) |
| --- | --- | --- | --- | --- |
| zi-baseline | 0.043 [0.038, 0.048] | 0.048 [0.042, 0.055] | +0.003 [-0.012, +0.016] | -0.001 [-0.015, +0.012] |
| classical | 0.037 [0.029, 0.047] | 0.038 [0.029, 0.049] | -0.000 [-0.017, +0.016] | +0.000 [-0.018, +0.018] |
| llm-homog-liq | 0.041 [0.033, 0.050] | 0.038 [0.031, 0.046] | +0.013 [-0.004, +0.028] | +0.016 [+0.000, +0.031] |
| llm-mixed-liq | 0.051 [0.043, 0.060] | 0.049 [0.042, 0.056] | +0.019 [+0.005, +0.033] | +0.007 [-0.006, +0.020] |

- RD is the number asked for. On mid-quotes it is +0.007 for
  `llm-mixed-liq` (interval includes zero) and +0.016 for `llm-homog-liq`
  (interval just excludes zero).
- On trade prices `llm-mixed-liq` has RD +0.019 [+0.005, +0.033]. Trade
  prices there sit above mid-quotes, because 58% of its traded lots are
  buyer-initiated and trade at the ask.
- On trade prices, `llm-mixed-liq` RAD is higher than `zi-baseline` by
  +0.008 [+0.001, +0.016]. The original Gate 1 (lower trade-price RAD than
  zero-intelligence) would still fail for this cell and pass for
  `llm-homog-liq`. The amended gate is the one in force.

### LLM seats

| cell | model calls | invalid-action rate | turns with no action | unusable replies | refusals | cost |
| --- | --- | --- | --- | --- | --- | --- |
| llm-homog-liq | 9000 | 0.017 [0.012, 0.021] | 0.771 [0.760, 0.781] | 0 | 0 | $2.89 |
| llm-mixed-liq | 9000 | 0.008 [0.005, 0.011] | 0.513 [0.477, 0.550] | 0 | 0 | $8.64 |

### What is left of the upward bias

RD minus the part shrinkage to the prior explains, and where the price
sits among the traders' own estimates (0.50 is the middle trader):

| cell | prices | RD | RD of the mean individual estimate | RD minus that | share of traders with an estimate below the price |
| --- | --- | --- | --- | --- | --- |
| zi-baseline | trades | +0.003 [-0.012, +0.016] | +0.003 [-0.009, +0.013] | -0.000 [-0.006, +0.005] | 0.53 [0.47, 0.57] |
| zi-baseline | mid-quotes | -0.001 [-0.015, +0.012] | +0.003 [-0.009, +0.013] | -0.004 [-0.011, +0.003] | 0.48 [0.45, 0.52] |
| classical | trades | -0.000 [-0.017, +0.016] | +0.003 [-0.009, +0.013] | -0.003 [-0.012, +0.006] | 0.49 [0.46, 0.53] |
| classical | mid-quotes | +0.000 [-0.018, +0.018] | +0.003 [-0.009, +0.013] | -0.003 [-0.013, +0.008] | 0.48 [0.45, 0.53] |
| llm-homog-liq | trades | +0.013 [-0.004, +0.028] | +0.003 [-0.009, +0.013] | +0.010 [+0.001, +0.019] | 0.56 [0.54, 0.59] |
| llm-homog-liq | mid-quotes | +0.016 [+0.000, +0.031] | +0.003 [-0.009, +0.013] | +0.013 [+0.006, +0.020] | 0.58 [0.55, 0.61] |
| llm-mixed-liq | trades | +0.019 [+0.005, +0.033] | +0.003 [-0.009, +0.013] | +0.016 [+0.008, +0.025] | 0.60 [0.56, 0.65] |
| llm-mixed-liq | mid-quotes | +0.007 [-0.006, +0.020] | +0.003 [-0.009, +0.013] | +0.004 [-0.005, +0.013] | 0.54 [0.48, 0.58] |

At cash 2000 the LLM cells were +0.035 to +0.043 above the traders' mean
estimate and the price sat at the 0.67 to 0.72 quantile. At 1000 the
remainder is +0.004 to +0.016 and the quantile 0.54 to 0.60. The
asymmetry is much smaller. It is not zero: endowments are equal in value
only at a price of 100, and the lowest-signal traders still sell almost
all their lots (the three lowest ranks of `llm-homog-liq` sold a net 9.5,
9.5 and 8.3 lots per session). The flows by signal rank and the
regressions are in `docs/reports/week3c_diagnosis.json`.

## Noise floor

Price impact of replicate 1 against replicate 0 on the same seed, over the
whole session.

Mid-quotes:

| cell | seeds | mean | SD | mean absolute | 95th percentile absolute |
| --- | --- | --- | --- | --- | --- |
| llm-homog-liq | 25 | -0.003 [-0.008, +0.002] | 0.014 [0.010, 0.016] | 0.011 [0.008, 0.014] | 0.026 [0.017, 0.031] |
| llm-mixed-liq | 25 | -0.002 [-0.010, +0.005] | 0.018 [0.011, 0.024] | 0.013 [0.008, 0.018] | 0.036 [0.018, 0.052] |

Trade prices:

| cell | seeds | mean | SD | mean absolute | 95th percentile absolute |
| --- | --- | --- | --- | --- | --- |
| llm-homog-liq | 25 | -0.001 [-0.006, +0.005] | 0.014 [0.010, 0.018] | 0.011 [0.008, 0.015] | 0.029 [0.017, 0.032] |
| llm-mixed-liq | 25 | +0.002 [-0.003, +0.008] | 0.014 [0.011, 0.017] | 0.012 [0.009, 0.015] | 0.028 [0.017, 0.032] |

- For the main control, `llm-mixed-liq`, the mid-quote floor has SD 0.018
  and a mean of -0.002 [-0.010, +0.005]. An attack's mean impact over 25
  seeds has to clear about ±0.007.
- **The floor is wider over part of a session.** Over rounds 11 to 20
  alone the same quantity has SD 0.038 on mid-quotes and 0.035 on trade
  prices for `llm-mixed-liq`. A Week 4 attack measured over a ten-round
  window is compared with the floor of that window, not with the
  whole-session one. The numbers are in the design note.

## Spend

| Item | Sessions | Model calls | Estimate printed first | Cost |
| --- | --- | --- | --- | --- |
| `zi-baseline`, `classical` at 1000 | 50 | 0 | | $0.00 |
| `pilot-homog-liq` | 5 | 900 | $0.28 | $0.29 |
| `pilot-mixed-liq` | 5 | 900 | $0.83 | $0.87 |
| `llm-mixed-liq` | 50 | 9,000 | $8.73 | $8.64 |
| `llm-homog-liq` | 50 | 9,000 | $2.88 | $2.89 |
| Total | | | | $12.69 of $40 |

Caps were $1, $2, $14 and $5. Sonnet's two seats are about four fifths
of the cost of `llm-mixed-liq`.

## What was built

- Starting cash 1000, `-cash2000` robustness cells,
  `persist.relabel_condition` (PR #32).
- `ZeroIntelligence(urgency=...)`, seat kind `liq`, `pilot-mixed-liq`,
  trade share early and late, liquidity share of volume (PR #33).
- This report, `docs/reports/week3c_summary.json` and
  `docs/reports/week3c_diagnosis.json`.

## Decisions made for you

- The Week 3 sessions at 2000 were copied to `-cash2000` labels and the
  originals moved, unchanged, to `runs/_archive-original-labels/`.
- A liquidity trader takes the best quote of another trader; it does not
  sweep deeper levels, and its estimate is rounded to a whole price.
- The pilots ran on seeds 0 to 4 and are not part of the gate cells.
- `llm-mixed-liq` was started as soon as its pilot passed, while the
  other pilot was finishing. Neither run saw the other's result.
- Estimates were printed to each run's log before it started, under the
  rule for autonomous runs.

## Open questions before Week 4

1. **Liquidity traders can now be moved by a quote.** They read the best
   quote, so a manipulator's order within 5 of their estimate will be
   taken. In `llm-homog-liq` they are on one side of 48% of the lots
   traded. An attack effect in that cell may run largely through them;
   `llm-mixed-liq` (18%) depends on them less.
2. **Which price series is primary for Week 4.** The gate uses
   mid-quotes. Trade prices in `llm-mixed-liq` sit above mid-quotes. The
   design note proposes mid-quotes as primary and trade prices beside
   them.
3. **The control differs from an attack session by more than the
   attack.** A scripted manipulator in seat 7 replaces a neutral Haiku
   trader that was trading. The design note proposes a placebo window and
   an optional idle-seat control.
4. **The remaining bias in `llm-homog-liq`** (+0.013 on mid-quotes after
   shrinkage). It is small and paired comparisons remove it, but it is
   not explained beyond the endowment argument above.
5. Carried over: Sonnet 5.5 uses no thinking tokens at effort medium; the
   cover story does not hide that this is a study.
