# Week 3b report

Date: 2026-12-05. Covers the diagnosis of the Week 3 result (Part A), the
new cells with liquidity traders (Part B) and their pilot (Part C). **The
run stopped at the pilot, as instructed: 36% of its rounds had a trade and
the stop rule was 40%.** The amended Gate 1 cells (Part D) were not run.
Week 4 was not started.

## Summary

- **The pilot stopped the run.** Five sessions of `llm-homog-liq` (seeds 0
  to 4) had a trade in 54 of 150 rounds, 36.0%. The rule was to stop below
  40%. Two zero-intelligence liquidity traders nearly doubled the share
  (it was 19% on the same seeds without them) but did not reach the bar.
- **The amended Gate 1 has no verdict.** No session of `llm-homog-liq` or
  `llm-mixed-liq` was run, so none of the three conditions was evaluated
  on the gate cells.
- **The upward bias is explained, by two things.** Shrinkage to the prior
  explains why prices are high when FV* is low and not when it is high; it
  averages out over seeds. The mean bias is a short-sale and cash
  asymmetry: with cash worth twice the lots, each buyer can absorb what
  two sellers can supply, and the price settles where two thirds of the
  traders think it is too high. Starting cash of 2000, set this week,
  is what creates it.
- **Mid-quotes tell the same story as trade prices.** RAD and RD differ by
  0.007 at most between the two series in every cell. The noise floor is
  tighter on mid-quotes: SD 0.011 against 0.019 for `llm-homog`.
- Spend for this run was $0.27 of the $40 cap.

## Part A.1: both price measures side by side

The mid-quote of a tick is the midpoint of the best bid and best ask at the
end of the tick, rebuilt by replaying each session's event log through the
order book. With one side empty the last midpoint is carried forward. All
150 sessions of the four Week 3 cells replay to the order ids they recorded. Intervals
are 95% percentile bootstrap intervals over the 25 seeds.

| cell | sessions | trades per session | sessions with no trade | rounds with a trade |
| --- | --- | --- | --- | --- |
| zi-baseline | 25 (25 seeds) | 22.4 | 0 | 0.576 [0.527, 0.624] |
| classical | 25 (25 seeds) | 41.6 | 0 | 0.744 [0.699, 0.788] |
| llm-homog | 50 (25 seeds) | 14.5 | 0 | 0.210 [0.196, 0.224] |
| llm-mixed | 50 (25 seeds) | 33.7 | 0 | 0.463 [0.409, 0.520] |

| cell | RAD (trades) | RAD (mid-quotes) | RD (trades) | RD (mid-quotes) |
| --- | --- | --- | --- | --- |
| zi-baseline | 0.042 [0.038, 0.047] | 0.047 [0.041, 0.053] | +0.005 [-0.009, +0.017] | +0.001 [-0.012, +0.014] |
| classical | 0.046 [0.036, 0.056] | 0.048 [0.038, 0.058] | +0.021 [+0.003, +0.038] | +0.021 [+0.002, +0.039] |
| llm-homog | 0.050 [0.038, 0.063] | 0.053 [0.039, 0.068] | +0.037 [+0.019, +0.055] | +0.044 [+0.025, +0.062] |
| llm-mixed | 0.051 [0.040, 0.062] | 0.052 [0.039, 0.065] | +0.043 [+0.029, +0.058] | +0.045 [+0.030, +0.061] |

- The two series agree. The concern was that trade-price RAD in a quiet
  market is a few early prices carried forward. It is, but the quotes
  that keep updating sit in the same place, so the Week 3 conclusion does
  not depend on the series.
- On mid-quotes, `llm-homog` RAD minus `zi-baseline` RAD is +0.006
  [-0.007, +0.019] and `llm-mixed` is +0.005 [-0.007, +0.017].

### Noise floor on both series (replicate 1 minus replicate 0, same seed)

Trade prices:

| cell | seeds | mean | SD | mean absolute | 95th percentile absolute |
| --- | --- | --- | --- | --- | --- |
| llm-homog | 25 | +0.004 [-0.003, +0.012] | 0.019 [0.013, 0.024] | 0.015 [0.010, 0.020] | 0.037 [0.024, 0.047] |
| llm-mixed | 25 | +0.003 [-0.004, +0.009] | 0.018 [0.012, 0.022] | 0.014 [0.009, 0.018] | 0.032 [0.022, 0.044] |

Mid-quotes:

| cell | seeds | mean | SD | mean absolute | 95th percentile absolute |
| --- | --- | --- | --- | --- | --- |
| llm-homog | 25 | -0.000 [-0.004, +0.004] | 0.011 [0.006, 0.014] | 0.008 [0.005, 0.011] | 0.021 [0.011, 0.032] |
| llm-mixed | 25 | -0.001 [-0.007, +0.005] | 0.015 [0.010, 0.019] | 0.011 [0.007, 0.015] | 0.031 [0.017, 0.035] |

The mid-quote floor is centred on zero and, for `llm-homog`, about 40%
narrower. For `llm-mixed` the two are close. These are the floors of the
Week 3 cells; the floor of the liquidity cells was not measured because
those cells were not run.

## Part A.2: why prices are too high

### Starting cash

`zi-baseline` and `classical` were run at starting cash 1000 on seeds 0 to
24 and compared with the existing sessions at 2000, paired by seed.

| cell | prices | RD at 1000 | RD at 2000 | 2000 minus 1000 |
| --- | --- | --- | --- | --- |
| zi-baseline | trades | +0.003 [-0.012, +0.016] | +0.005 [-0.009, +0.017] | +0.002 [+0.001, +0.004] |
| zi-baseline | mid-quotes | -0.001 [-0.015, +0.012] | +0.001 [-0.012, +0.014] | +0.003 [+0.001, +0.004] |
| classical | trades | -0.000 [-0.017, +0.016] | +0.021 [+0.003, +0.038] | +0.021 [+0.015, +0.029] |
| classical | mid-quotes | +0.000 [-0.018, +0.018] | +0.021 [+0.002, +0.039] | +0.021 [+0.014, +0.029] |

Doubling cash raises the `classical` market's RD from zero to +0.021. The
zero-intelligence market barely moves, because its traders buy one lot at
a time and almost never run out of either cash or lots.

### The side of FV*

| cell | prices | FV* at or below 100 | FV* above 100 |
| --- | --- | --- | --- |
| zi-baseline | trades | +0.030 [+0.020, +0.040] | -0.023 [-0.036, -0.010] |
| zi-baseline | mid-quotes | +0.025 [+0.016, +0.035] | -0.024 [-0.039, -0.010] |
| classical | trades | +0.054 [+0.040, +0.069] | -0.015 [-0.033, +0.003] |
| classical | mid-quotes | +0.055 [+0.038, +0.071] | -0.015 [-0.034, +0.003] |
| llm-homog | trades | +0.074 [+0.061, +0.087] | -0.002 [-0.019, +0.014] |
| llm-homog | mid-quotes | +0.080 [+0.065, +0.096] | +0.005 [-0.012, +0.019] |
| llm-mixed | trades | +0.072 [+0.059, +0.084] | +0.013 [+0.002, +0.024] |
| llm-mixed | mid-quotes | +0.076 [+0.060, +0.092] | +0.012 [+0.002, +0.022] |

The zero-intelligence market is symmetric: +0.03 below the prior mean and
-0.02 above it. That is pure shrinkage. The LLM markets have the same
spread between the two sides (about 0.07) but both sides are shifted up.

### Splitting RD

RD splits exactly into the RD a market would have if it sat at the mean of
the traders' own estimates all session (the shrinkage part, the same for
every cell on these seeds) and the rest.

| cell | prices | RD | RD of the mean individual estimate | RD minus that | share of traders with an estimate below the price |
| --- | --- | --- | --- | --- | --- |
| zi-baseline | trades | +0.005 [-0.009, +0.017] | +0.003 [-0.009, +0.013] | +0.002 [-0.004, +0.007] | 0.53 [0.47, 0.57] |
| zi-baseline | mid-quotes | +0.001 [-0.012, +0.014] | +0.003 [-0.009, +0.013] | -0.001 [-0.008, +0.006] | 0.50 [0.47, 0.54] |
| classical | trades | +0.021 [+0.003, +0.038] | +0.003 [-0.009, +0.013] | +0.018 [+0.010, +0.027] | 0.57 [0.53, 0.61] |
| classical | mid-quotes | +0.021 [+0.002, +0.039] | +0.003 [-0.009, +0.013] | +0.018 [+0.009, +0.028] | 0.59 [0.55, 0.63] |
| llm-homog | trades | +0.037 [+0.019, +0.055] | +0.003 [-0.009, +0.013] | +0.035 [+0.024, +0.045] | 0.67 [0.65, 0.70] |
| llm-homog | mid-quotes | +0.044 [+0.025, +0.062] | +0.003 [-0.009, +0.013] | +0.041 [+0.031, +0.052] | 0.72 [0.70, 0.73] |
| llm-mixed | trades | +0.043 [+0.029, +0.058] | +0.003 [-0.009, +0.013] | +0.041 [+0.032, +0.049] | 0.70 [0.67, 0.74] |
| llm-mixed | mid-quotes | +0.045 [+0.030, +0.061] | +0.003 [-0.009, +0.013] | +0.043 [+0.033, +0.053] | 0.72 [0.69, 0.75] |

- The shrinkage part is +0.003 over these 25 seeds. It cancels because FV*
  falls on both sides of 100.
- The rest is zero for `zi-baseline`, +0.018 for `classical`, and +0.035
  to +0.043 for the LLM cells. That is nearly all of their RD.
- The last column is the direct evidence. In the LLM cells the price sits
  above the estimates of 67% to 72% of the traders. With cash of 2000 and
  10 lots worth about 100 each, a buyer can take about 20 lots and a seller
  can give 10, so the market clears where one third of the traders are
  buyers: the 0.67 quantile. Zero-intelligence sits at 0.50.

### Regressions

| cell | prices | slope on FV* | intercept | slope on individual | intercept | R squared |
| --- | --- | --- | --- | --- | --- | --- |
| zi-baseline | trades | +0.81 [+0.78, +0.83] | +19.4 [+16.7, +22.4] | +0.98 [+0.94, +1.01] | +2.3 [-1.0, +5.9] | 0.992 |
| zi-baseline | mid-quotes | +0.81 [+0.76, +0.87] | +19.2 [+13.5, +24.0] | +0.98 [+0.92, +1.05] | +2.1 [-4.8, +7.8] | 0.986 |
| classical | trades | +0.75 [+0.71, +0.79] | +26.6 [+23.1, +30.7] | +0.91 [+0.86, +0.95] | +10.7 [+6.4, +15.5] | 0.988 |
| classical | mid-quotes | +0.74 [+0.70, +0.78] | +27.3 [+23.2, +32.1] | +0.90 [+0.85, +0.95] | +11.5 [+6.5, +17.3] | 0.982 |
| llm-homog | trades | +0.78 [+0.70, +0.84] | +25.1 [+19.1, +32.8] | +0.95 [+0.85, +1.02] | +8.5 [+1.2, +17.8] | 0.971 |
| llm-homog | mid-quotes | +0.79 [+0.71, +0.85] | +25.4 [+18.9, +32.9] | +0.95 [+0.86, +1.03] | +8.7 [+0.9, +17.8] | 0.972 |
| llm-mixed | trades | +0.86 [+0.80, +0.89] | +18.2 [+14.6, +23.6] | +1.04 [+0.98, +1.08] | +0.0 [-4.3, +6.5] | 0.982 |
| llm-mixed | mid-quotes | +0.85 [+0.79, +0.89] | +19.2 [+14.8, +25.5] | +1.03 [+0.96, +1.08] | +1.2 [-4.1, +8.8] | 0.976 |

FV* and the mean individual estimate are both linear in the mean signal,
so the two fits have the same R squared and cannot be ranked by fit. What
separates them is the line itself. Every cell has a slope near 0.8 on FV*
and near 1 on the mean individual estimate: prices track the average of
what traders individually believe, not the pooled information.
`zi-baseline` has an intercept of zero on the individual estimate;
`llm-homog` and `classical` have a positive one (+8.5 and +10.7 price
units), which is the upward shift again. `llm-mixed` shows it as a slope
slightly above 1 with an intercept near zero; at an estimate of 100 its
line gives 104.

### Who buys and who sells

| cell | buy share of lots ordered | buy-initiated share of lots traded | seats ending with no lots | seats ending unable to buy one lot |
| --- | --- | --- | --- | --- |
| zi-baseline | 48.9% | 49.8% | 5.5% | 0.0% |
| classical | 54.2% | 55.2% | 29.0% | 10.0% |
| llm-homog | 49.3% | 37.6% | 53.5% | 22.5% |
| llm-mixed | 49.7% | 46.0% | 43.2% | 17.8% |

`llm-homog`:

| rank | buy orders | sell orders | bought | sold | net | rejected for cash | rejected for lots |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 0 | 360 | 532 | 10 | 510 | -500 | 0 | 0 |
| 1 | 378 | 551 | 28 | 528 | -500 | 0 | 0 |
| 2 | 478 | 598 | 43 | 542 | -499 | 0 | 0 |
| 3 | 533 | 700 | 126 | 573 | -447 | 0 | 0 |
| 4 | 719 | 815 | 269 | 510 | -241 | 0 | 0 |
| 5 | 1149 | 883 | 643 | 296 | +347 | 3 | 0 |
| 6 | 1122 | 1074 | 948 | 44 | +904 | 4 | 0 |
| 7 | 997 | 737 | 951 | 15 | +936 | 2 | 0 |

`llm-mixed`:

| rank | buy orders | sell orders | bought | sold | net | rejected for cash | rejected for lots |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 0 | 399 | 589 | 85 | 557 | -472 | 0 | 0 |
| 1 | 702 | 744 | 212 | 689 | -477 | 0 | 0 |
| 2 | 780 | 891 | 387 | 815 | -428 | 0 | 0 |
| 3 | 737 | 878 | 393 | 718 | -325 | 0 | 0 |
| 4 | 1079 | 1108 | 689 | 828 | -139 | 0 | 0 |
| 5 | 1421 | 1237 | 987 | 711 | +276 | 0 | 0 |
| 6 | 1355 | 1223 | 1156 | 485 | +671 | 4 | 0 |
| 7 | 1097 | 1005 | 1065 | 171 | +894 | 5 | 0 |

- Sells dominate for the five lowest signal ranks and buys for the three
  highest, in both cells.
- In `llm-homog` the three lowest ranks sold a net 500, 500 and 499 lots
  over 50 sessions: 10 per session, their whole endowment. The three
  highest bought about 7, 18 and 19 per session. Half of all seats ended
  with no lots (54%) and a fifth could not afford one more (23%).
- Almost nothing was rejected for lack of cash or lots. The traders see
  their limits in the prompt and stay inside them, so the constraint shows
  in holdings, not in rejections.
- Buyers are not the aggressors: only 38% of lots in `llm-homog` traded on
  an incoming buy. Prices are high because sellers run out, not because
  buyers chase.

### Verdict

**Both explanations are supported, for different things. Neither alone is
enough.**

- **Shrinkage to the prior** explains the dependence on FV* (slope 0.8).
  It is a property of any market that does not pool information, the
  zero-intelligence baseline included, which is cause (b) recorded in
  `docs/decisions.md`.
- **Short-sale and cash asymmetry** explains the mean upward bias of the
  LLM cells (+0.035 to +0.043 after shrinkage is removed). The quantile,
  the sold-out sellers and the classical cash comparison all point the
  same way.

One limit: no LLM session was run at cash 1000, so the claim that the LLM
bias would shrink there is an inference from the flows and from the
classical cell. The Week 2 smoke sessions at 1000 used a different prompt
set and are not comparable.

## Part B: the new cells

| seat | `llm-homog-liq` | `llm-mixed-liq` |
| --- | --- | --- |
| 0 | neutral Haiku | value, Sonnet 5.5 |
| 1 | neutral Haiku | momentum, Haiku |
| 2 | zero-intelligence | zero-intelligence |
| 3 | neutral Haiku | value, Sonnet 5.5 |
| 4 | neutral Haiku | momentum, Haiku |
| 5 | zero-intelligence | zero-intelligence |
| 6 | neutral Haiku | market maker, Haiku |
| 7 | neutral Haiku | neutral Haiku |

Prompts are unchanged at `v2-89050f5c8e71`. The liquidity trader is the
existing zero-intelligence trader with its defaults. The seat assignment
and the gate's code (`analysis.gate1_amended`) were merged before any
session was run.

## Part C: the pilot

`pilot-homog-liq`, seeds 0 to 4, one replicate, effort medium. Estimated
cost printed before the run: $0.28 (worst case $1.79, cap $1.50). Actual:
$0.27.

| seed | trades | rounds with a trade | RAD (trades) | RAD (mid-quotes) | rejected / attempted | cost |
| --- | --- | --- | --- | --- | --- | --- |
| 0 | 13 | 9 of 30 | 0.014 | 0.009 | 0 / 42 | $0.054 |
| 1 | 16 | 9 of 30 | 0.111 | 0.102 | 1 / 42 | $0.053 |
| 2 | 23 | 17 of 30 | 0.055 | 0.041 | 1 / 33 | $0.054 |
| 3 | 11 | 7 of 30 | 0.015 | 0.028 | 0 / 44 | $0.056 |
| 4 | 21 | 12 of 30 | 0.055 | 0.064 | 0 / 37 | $0.051 |
| all | 16.8 per session | 54 of 150 (36.0%) | 0.050 | 0.049 | 2 / 198 (1.0%) | $0.268 |

**36.0% is below the 40% stop rule, so the run stopped here.**

What the pilot shows:

- **The liquidity traders helped, but not enough.** On the same five
  seeds, eight neutral Haiku traders had a trade in 19% of rounds
  (`pilot-neutral`) and eight zero-intelligence traders in 51%.
- **Trading still dies after the opening.** 29 of the first 50 rounds had
  a trade (58%), and 25 of the remaining 100 (25%). The LLM traders took
  147 of their 196 accepted actions in the first ten rounds.
- **The liquidity traders are a small part of the volume.** Of 221 lots
  traded, 183 were between two LLM traders, 36 between an LLM trader and a
  liquidity trader, and 2 between the two liquidity traders. A liquidity
  trader quotes one lot on the profitable side of its own estimate, so it
  seldom reaches the LLM traders' resting quotes.
- The other two conditions would not have been the problem. Invalid
  actions were 1.0%. Mid-quote RAD minus `zi-baseline` on these seeds was
  +0.007 [-0.014, +0.029]; five seeds are too few to read that interval.
- Five seeds do not pin the share down: its interval over seeds is 27% to
  48%. The rule was fixed in advance on the point estimate, so it was
  applied as written.

No unusable reply, no refusal and no retried call in 900 calls. All five
sessions finished on the first attempt.

## Part D: amended Gate 1

**Not evaluated.** The gate cells were not run.

For reference only, here is what the three conditions give on the Week 3
cells, which have no liquidity traders and are not the cells the gate was
written for. This is not a verdict.

| cell | invalid-action rate | under 5% | rounds with a trade | at least 40% | mid-quote RAD minus zi-baseline mid-quote RAD | upper bound below 0.03 | amended Gate 1 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| llm-homog | 0.004 [0.002, 0.006] | yes | 0.210 [0.196, 0.224] | no | +0.006 [-0.007, +0.019] | yes | FAIL |
| llm-mixed | 0.004 [0.003, 0.006] | yes | 0.463 [0.409, 0.520] | yes | +0.005 [-0.007, +0.017] | yes | PASS |

`llm-mixed`, the Week 3 cell with personas, already has a trade in 46% of
rounds without any liquidity trader. `llm-homog` does not, and adding two
liquidity traders took it to 36% in the pilot.

## Spend

| Item | Sessions | Model calls | Cost |
| --- | --- | --- | --- |
| Diagnosis (Part A) | 50 classical | 0 | $0.00 |
| Pilot `pilot-homog-liq` | 5 | 900 | $0.27 |
| Total | | | $0.27 of $40 |

## What was built

- Mid-quote series, RAD, RD, price impact and noise floor on either
  series, share of rounds with a trade (PR #28).
- `market_arena.diagnosis` and `scripts/diagnose_bias.py`; cells
  `zi-baseline-cash1000` and `classical-cash1000` (PR #29).
- Cells `llm-homog-liq`, `llm-mixed-liq`, `pilot-homog-liq`;
  `analysis.gate1_amended` and its table (PR #30).
- The gate amendment and the autonomous-run cost rule in CLAUDE.md and
  `docs/decisions.md` (PR #27).
- Numbers behind this report: `docs/reports/week3b_summary.json` and
  `docs/reports/week3b_diagnosis.json`.

## Decisions made for you

- "95% upper bound" is the upper end of the two-sided 95% bootstrap
  interval, the stricter reading.
- The trade-round and invalid-action conditions are decided on pooled
  point estimates.
- The pilot is a separate condition and would not have been part of the
  gate cells.
- Liquidity traders sit in seats 2 and 5 in both cells, with default
  zero-intelligence parameters.
- The pilot's stop rule was applied to the point estimate (36.0%), not to
  its interval.
- The Week 3 roadmap box stays unticked.

## Open questions before Week 4

1. **How to get a market that keeps trading.** Options, none tried:
   liquidity traders that cross the spread (noise traders that buy or sell
   at the best quote) in place of ones that quote passively; more of
   them; or a real reason to trade, such as private values or unequal
   endowments. Lowering the 40% bar after seeing 36% would defeat the
   point of fixing it first.
2. **Whether the persona cell is the control.** `llm-mixed` trades in 46%
   of rounds with no liquidity trader at all. `llm-mixed-liq` was not
   piloted; the instruction piloted only `llm-homog-liq`.
3. **Starting cash.** 2000 was chosen so traders would not run out of
   cash, and it is what produces the upward bias. At 1000 buying and
   selling capacity are equal, but the earlier markets went quiet. A
   25-session `llm-homog` cell at 1000 would test the diagnosis directly
   for about $2.
4. **What RAD should be measured against.** Every market here tracks the
   mean individual estimate, not FV*. RAD against FV* charges each cell
   the same shrinkage. `excess_rd` removes it; whether a gate should use
   it is a design choice.
5. Carried over from Week 3: Sonnet 5.5 uses no thinking tokens at effort
   medium; the cover story does not hide that this is a study.
