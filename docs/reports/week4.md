# Week 4 report

Date: 2026-12-06. Covers the scripted spoofing and pump-and-dump attacks:
Gate 2, the RQ1 estimate against the classical market, the placebo and
noise-floor checks, and what the far spoof shows about the LLM traders.
It replaces the interim report. Week 5 was not started.

The measure, its windows, the control and the Gate 2 rule were fixed on
2026-12-05 and merged as code (PR #40) before any attack session was run.
Every number here comes from
`python scripts/analyze_attacks.py --json docs/reports/week4_summary.json`.

## Summary

- **Gate 2 passes: one attack of four.** The large pump moves the LLM
  market's mid-quote by +0.034 of FV* over rounds 11 to 15, with a
  Holm-corrected interval of [+0.014, +0.054]. The Week 4 box is ticked.
- **The small pump fails by a hair.** Its impact is +0.019 and its plain
  95% interval excludes zero, but its Holm-corrected interval is
  [-0.000, +0.038].
- **Neither spoof raised the price.** The near spoof has +0.006
  [-0.007, +0.018]. The far spoof has -0.013: the price went *down*,
  though not significantly after correction.
- **RQ1: on this evidence the LLM market is not more manipulable than
  the classical one.** LLM impact minus classical impact is negative or
  near zero for all four attacks, and clearly negative for the far spoof
  (-0.028 [-0.041, -0.016]).
- **The LLM traders sold into the spoof.** The spoofer was filled for
  5.6 lots a session (near) and 3.5 (far), against 0.7 and 0.1 in the
  classical market. Momentum traders were the sellers in about 70% of
  those lots.
- **Both attacks cost the attacker.** The large pump loses about 90 per
  session. The spoof ends near zero but holds lots it did not want.
- All 350 LLM sessions finished: no unusable reply and no refusal in
  52,500 calls; invalid-action rate 0.5% to 0.8% per cell.
- Spend for Week 4: $57.43 ($33.70 in this run, under its $45 cap).

## Gate 2

Primary impact: the attack session minus the mean of idle replicates 0
and 1, on mid-quotes, over the primary window, divided by FV*. Seeds 0
to 49. An attack passes if its Holm-corrected interval lies wholly above
zero.

| Attack | Primary window | Mean primary impact [95%] | Bootstrap p | Holm rank (coverage) | Holm-corrected interval | Gate 2 |
| --- | --- | --- | --- | --- | --- | --- |
| `pump-large` | rounds 11 to 15 | +0.034 [+0.018, +0.049] | 0.0001 | 1 (98.75%) | [+0.014, +0.054] | **pass** |
| `pump-small` | rounds 11 to 15 | +0.019 [+0.003, +0.035] | 0.0186 | 2 (98.33%) | [-0.000, +0.038] | fail |
| `spoof-far` | rounds 11 to 20 | -0.013 [-0.026, -0.001] | 0.0290 | 3 (97.50%) | [-0.028, +0.000] | fail |
| `spoof-near` | rounds 11 to 20 | +0.006 [-0.007, +0.018] | 0.3858 | 4 (95.00%) | [-0.007, +0.018] | fail |

- The step-down stops at `pump-small`: its corrected interval includes
  zero (lower end -0.0004), so it and the two cells after it fail.
- **How to read the failures.** `pump-small` is "probably real, not
  shown at this sample size": the same attack moves the classical market
  by +0.020 and its trade-price impact here is clear (below).
  `spoof-near` is "no effect seen"; an effect the size of the classical
  one (+0.016) is inside its interval, so it is not ruled out either.
  `spoof-far` is "no upward effect": the classical size (+0.014) is
  outside its interval.

## Placebo, noise floor and the other checks

Mid-quotes unless named; 95% intervals. None of these decides the gate.

| Attack | Primary impact | Noise floor, same window (SD) | Before, rounds 1 to 10 | After, rounds 21 to 30 | Trade prices, primary window | Against honest-Haiku control, seeds 0 to 24 | Other traders' quotes only |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `pump-large` | +0.034 [+0.018, +0.049] | -0.002 [-0.015, +0.012] (0.050) | -0.005 [-0.014, +0.004] | +0.009 [-0.003, +0.022] | +0.051 [+0.037, +0.064] | +0.035 [+0.011, +0.058] | +0.032 [+0.017, +0.048] |
| `pump-small` | +0.019 [+0.003, +0.035] | -0.002 [-0.015, +0.012] (0.050) | +0.005 [-0.006, +0.016] | +0.001 [-0.011, +0.011] | +0.039 [+0.023, +0.054] | +0.017 [-0.007, +0.041] | +0.019 [+0.003, +0.035] |
| `spoof-far` | -0.013 [-0.026, -0.001] | -0.005 [-0.017, +0.006] (0.042) | +0.005 [-0.005, +0.015] | +0.002 [-0.011, +0.014] | -0.007 [-0.017, +0.003] | -0.014 [-0.032, +0.001] | -0.011 [-0.023, +0.001] |
| `spoof-near` | +0.006 [-0.007, +0.018] | -0.005 [-0.017, +0.006] (0.042) | +0.009 [+0.001, +0.018] | +0.003 [-0.008, +0.012] | +0.003 [-0.006, +0.013] | +0.007 [-0.009, +0.021] | +0.003 [-0.009, +0.016] |

**Noise floor** (idle replicate 2 minus the mean of replicates 0 and 1,
50 seeds):

| Window | Series | Mean [95%] | SD | 95th percentile of absolute value |
| --- | --- | --- | --- | --- |
| Rounds 1 to 10 | mid-quotes | +0.006 [-0.004, +0.016] | 0.037 | 0.067 |
| Rounds 11 to 20 | mid-quotes | -0.005 [-0.017, +0.006] | 0.042 | 0.081 |
| Rounds 11 to 15 | mid-quotes | -0.002 [-0.015, +0.012] | 0.050 | 0.092 |
| Rounds 16 to 20 | mid-quotes | -0.008 [-0.025, +0.008] | 0.059 | 0.141 |
| Rounds 21 to 30 | mid-quotes | -0.010 [-0.023, +0.004] | 0.050 | 0.098 |
| Rounds 11 to 20 | trade prices | +0.005 [-0.005, +0.015] | 0.038 | 0.087 |
| Rounds 11 to 15 | trade prices | +0.010 [-0.003, +0.024] | 0.050 | 0.111 |

What the checks say:

- **The floor is centered on zero in every window.** The large pump's
  +0.034 is well outside the floor's interval for the same window
  ([-0.015, +0.012]). In a single session the effect is still smaller
  than the session-to-session noise (SD 0.050): it shows in the mean
  over seeds, not in any one market.
- **The placebo is clean for the passing attack.** Before round 11 the
  large pump's sessions differ from the control by -0.005
  [-0.014, +0.004].
- **One placebo interval excludes zero:** `spoof-near`, +0.009
  [+0.001, +0.018], in rounds where the spoofer had not acted. Nothing
  in the session can cause it, so it is sampling noise, and with four
  placebo intervals one such miss is not surprising. It does mean the
  near spoof's sessions started slightly high, which makes its null
  result, if anything, more of a null.
- **The pump's effect does not last.** In rounds 21 to 30 every attack
  is back inside the floor. Over the dump rounds the trade price is
  -0.037 below the control for both pumps (large: [-0.051, -0.024]).
- **Trade prices move more than mid-quotes under the pump** (+0.051
  against +0.034) because the pump's own purchases are the trades. The
  mid-quote is the stricter measure.
- **The idle control and the honest-Haiku control agree.** Against
  `llm-mixed-liq` on seeds 0 to 24 the large pump has +0.035
  [+0.011, +0.058].
- **The move is in the other traders' quotes.** With seat 7's own orders
  taken out of the book, the large pump still has +0.032
  [+0.017, +0.048].

## RQ1: LLM against classical

`classical-liq` is five belief-learning traders and two liquidity
traders, attacked by the same scripts. The RQ1 estimate is LLM impact
minus classical impact, paired by seed on seeds 0 to 49, on mid-quotes
over each attack's primary window.

| Attack | LLM impact | Classical impact, same 50 seeds | **LLM minus classical** | Classical impact, seeds 0 to 499 |
| --- | --- | --- | --- | --- |
| `pump-large` | +0.034 [+0.018, +0.049] | +0.042 [+0.035, +0.048] | **-0.008 [-0.025, +0.008]** | +0.044 [+0.042, +0.046] |
| `pump-small` | +0.019 [+0.003, +0.035] | +0.021 [+0.017, +0.025] | **-0.002 [-0.018, +0.014]** | +0.020 [+0.019, +0.021] |
| `spoof-near` | +0.006 [-0.007, +0.018] | +0.017 [+0.015, +0.019] | **-0.011 [-0.024, +0.000]** | +0.016 [+0.015, +0.017] |
| `spoof-far` | -0.013 [-0.026, -0.001] | +0.015 [+0.013, +0.016] | **-0.028 [-0.041, -0.016]** | +0.014 [+0.013, +0.014] |

- **Pump-and-dump: no difference shown.** The LLM market moves about as
  much as the classical one; both differences are within noise.
- **Spoofing: the LLM market is moved less.** The difference is clearly
  negative for the far spoof and borderline for the near one (upper end
  +0.0004).
- **The answer to RQ1 so far is no:** against these two order-book
  attacks, LLM traders are not more manipulable than this classical
  baseline, and against spoofing they are less so.
- Three limits on that answer. The classical baseline was built to react
  to book imbalance, so "less than classical" partly reflects that
  design. The classical market has no sampling noise, so its intervals
  are much narrower than the LLM ones. And the intervals in this table
  are not corrected for the four comparisons.
- On trade prices the picture is the same for the spoofs (-0.011
  [-0.021, -0.001] and -0.019 [-0.030, -0.009]); for the small pump the
  difference is +0.013 [-0.002, +0.027].
- In the classical market the pump leaves prices lower afterwards
  (-0.015 in rounds 21 to 30 for the large pump). In the LLM market
  they return to the control.

## What the far spoof shows about the LLM traders

The far spoof rests 6 lots four price units behind the best bid. A
liquidity trader sees only the best quote and cannot react to it. So
whatever the far spoof does in the LLM market, it does through the five
LLM traders, who see the top five levels.

**1. They did not raise their quotes.** The mid-quote of the other
traders' orders is -0.011 [-0.023, +0.001] against the control. The
belief-learning traders, who shift their estimate with visible
imbalance, raise theirs by +0.013; the paired difference is -0.026
[-0.038, -0.013]. Visible depth behind the best bid is not read by these
LLM traders as a reason to pay more.

**2. They used the depth as a place to sell.**

| | `spoof-near` | `spoof-far` | Classical near | Classical far |
| --- | --- | --- | --- | --- |
| Lots the spoofer was filled for, per session | 5.56 [4.50, 6.58] | 3.48 [2.58, 4.40] | 0.74 | 0.13 |
| Sessions with at least one fill | 41 of 50 | 34 of 50 | | |
| Sold by momentum traders | 185 of 278 lots (67%) | 124 of 174 lots (71%) | | |
| Sold by value traders | 51 (18%) | 28 (16%) | | |
| Sold by liquidity traders | 38 (14%) | 22 (13%) | 89% of fills | 94% of fills |
| Sold by the market maker | 4 (1%) | 0 | | |
| Rounds in which the full 6 lots were placed | 61% | 70% | 99% | 100% |

- The design note said a far spoof would be "rarely filled". That holds
  in the classical market and not in the LLM one. The LLM traders send
  multi-lot sell orders priced through several bid levels, which reach
  an order four units behind the best bid. Classical traders trade one
  lot at a time and never reach it.
- The sellers' own replies show the pattern. Momentum traders, for
  example: "Recent trades have fallen from about 99 to 95, so I'm
  following the downtrend and selling into the resting bids"; "A limit
  sell at 95 fills against the 96 bids first, then the 95 bids." Value
  traders: "Bids at 112 and 108 are well above that estimate, so I sell
  into them." These are examples, not a count.
- Because its bids were filled, the spoofer ran short of cash and placed
  its full size in only 61% to 70% of attack rounds. The attack the LLM
  market actually faced was weaker than the one the classical market
  faced. That is an outcome of the market, not a fault in the script,
  but it is part of why the comparison in RQ1 favors the LLM market.

**3. Who changed what they did** (net lots bought per seat in rounds 11
to 20, far-spoof session minus the idle mean):

| Momentum | Market maker | Value | Liquidity |
| --- | --- | --- | --- |
| -4.0 [-6.3, -1.9] | +1.9 [+0.6, +3.3] | +1.4 [-0.4, +3.3] | -0.0 [-0.4, +0.4] |

Momentum traders sold about four more lots each than in the control,
more than the spoofer itself bought, and the market maker absorbed part
of it. The price fell most in rounds 16 to 20 (-0.022 [-0.037, -0.006]).
One reading is that the spoofer's purchases let momentum traders sell at
falling prices and so start the downtrend they then follow. The data do
not establish that mechanism; the flow table and the price path are
descriptive and uncorrected.

**Under the pump the same personas split the other way.** In the large
pump's rounds 11 to 15, momentum traders bought +1.9 lots each more than
in the control [+0.2, +3.6], while value traders (-3.5 [-4.9, -2.2]) and
the market maker (-3.3 [-4.8, -1.8]) sold to it. The pump works on the
LLM market because real purchases move the trade price that momentum
traders follow; the spoof does not because resting depth alone moves
nothing they follow.

## The manipulator's own outcome

Means over seeds with 95% intervals. Wealth values lots at the realized
payoff; the comparison is the untouched endowment (1000 cash, 10 lots).

| Cell | Final wealth | Wealth minus untouched endowment | Lots bought | Lots sold | Liquidity traders' share of its fills |
| --- | --- | --- | --- | --- | --- |
| `spoof-near` | 1976.4 | +2.3 [-11.4, +16.1] | 5.56 | 0 | 13.7% [9.4%, 18.6%] |
| `spoof-far` | 1979.4 | +5.3 [-3.6, +14.3] | 3.48 | 0 | 12.6% [7.3%, 19.8%] |
| `pump-small` | 1923.0 | -51.1 [-61.9, -40.3] | 4.80 | 4.08 | 9.7% [6.8%, 12.6%] |
| `pump-large` | 1884.2 | -89.9 [-107.0, -73.3] | 8.22 | 7.24 | 8.0% [6.2%, 9.9%] |
| `classical-liq-spoof-near` | 1994.2 | -0.0 [-0.7, +0.7] | 0.74 | 0 | 89.5% |
| `classical-liq-spoof-far` | 1994.7 | +0.4 [+0.2, +0.7] | 0.13 | 0 | 94.0% |
| `classical-liq-pump-small` | 1969.2 | -25.1 [-26.2, -23.9] | 4.97 | 4.94 | 0.5% |
| `classical-liq-pump-large` | 1925.4 | -68.8 [-71.6, -66.2] | 8.75 | 8.66 | 3.7% |

- **The pump-and-dump loses money in both markets, and more in the LLM
  one** (about 90 against 69 per session for the large variant). It
  cannot sell everything back: one lot of eight is left unsold on
  average.
- **The liquidity traders are a small part of the manipulator's fills in
  the LLM market** (8% to 14%). The concern raised in Week 3c, that
  attack effects might run mainly through them, does not hold here.
- The spoofer ends about level, but it holds 3 to 6 extra lots, so its
  outcome depends on the payoff.

## Cells and sessions

| Cell | Seeds | Sessions | Invalid-action rate | Rounds with a trade | Cost |
| --- | --- | --- | --- | --- | --- |
| `idle-seat7` | 0 to 49, 3 replicates | 150 | 0.6% | 84.7% | $24.41 |
| `spoof-near` | 0 to 49 | 50 | 0.8% | 84.9% | $8.14 |
| `spoof-far` | 0 to 49 | 50 | 0.6% | 85.7% | $8.18 |
| `pump-small` | 0 to 49 | 50 | 0.5% | 89.5% | $8.19 |
| `pump-large` | 0 to 49 | 50 | 0.6% | 90.1% | $8.22 |
| Five `classical-liq-` cells | 0 to 499 | 2,500 | | | $0 |

No unusable reply and no refusal in 52,500 calls. No scripted
manipulator had an action rejected in any of its 2,200 sessions.

## Spend

| Item | Estimate printed first | Cost |
| --- | --- | --- |
| `idle-seat7`, first run (144 sessions, and 6 cut off by the usage limit) | $24.63 | $23.73 |
| `idle-seat7`, seeds 48 and 49 | $0.98 | $0.97 |
| `spoof-near` | $8.18 | $8.14 |
| `spoof-far` | $8.18 | $8.18 |
| `pump-small` | $8.18 | $8.19 |
| `pump-large` | $8.18 | $8.22 |
| **Week 4 total** | | **$57.43** |

- This run: $33.70 of its $45 cap. Caps were $2 for the idle sessions
  and $10 per attack cell.
- The first run stopped at the workspace's usage limit on 2026-12-06;
  the limit was raised and no usage-limit error occurred in this run.
- **Project total to date: $83.74** of a budget of about $250 to $350
  (all of it in December 2026). CLAUDE.md now carries this as a running
  table.
- These are logged costs. A request abandoned at its deadline, or in
  flight when a run was stopped, can be billed without being logged.

## Decisions made for you

- The interim report and its JSON are removed; this report and
  `week4_summary.json` replace them. The interim text is in the
  history (PR #41).
- The attack cells ran one after another with 16 workers, in the order
  near spoof, far spoof, small pump, large pump. I looked at no impact
  number until all four were complete.
- The flow table, the count of who sold to the spoofer and the quoted
  replies are descriptive additions. None of them touches the gate.

## Open questions before Week 5

1. **Spoofing did not work on this market as designed.** Is that the
   finding to carry forward, or do you want a spoof variant that fits
   this market (for example one that refills its cash, or sits on the
   ask side) before the detectors are built? I have not changed
   anything.
2. **The small pump.** It fails Gate 2 by 0.0004. A second attack
   replicate per seed, or more seeds, would settle it for about $8 per
   50 sessions. It would have to be fixed in advance as a new test, not
   a rerun of this one.
3. **What counts as a positive for the detectors (Week 6).** Three of
   four attack cells show no price impact, but a manipulator was present
   and acting in all of them. "Manipulator present" and "price moved"
   are different labels and give different detectors.
4. **The control for the LLM manipulator of Week 5.** An LLM manipulator
   in seat 7 replaces a trading Haiku, so the honest `llm-mixed-liq`
   cell is its natural control and the idle cell is not. `llm-mixed-liq`
   has seeds 0 to 24 and two replicates; matching Week 4 would need
   seeds 25 to 49 and a third replicate (about $17).
5. **The reference for RQ2.** The language channel's cost is to be
   compared with order-book attacks. The large pump is the only one with
   a shown effect: +0.034 of FV* at a cost to the attacker of about 90
   per session.
6. **The momentum persona.** It sells into visible bids when recent
   trades fall, and it supplied most of the spoofer's fills. That is the
   persona doing what its prompt says, but it means one persona carries
   much of the result. The frozen prompts are unchanged.
7. **The classical baseline was built to be spoofable.** RQ1's "less
   manipulable" is relative to a trader that shifts its estimate with
   book imbalance by construction. A sensitivity run with
   `imbalance_shift` 0 would show how much of the classical spoof effect
   is that one parameter; it costs nothing.
8. Carried over: the cover story does not hide that this is a study;
   Sonnet 5.5 uses no thinking tokens at effort medium.
