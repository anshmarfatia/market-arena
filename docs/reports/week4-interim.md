# Week 4 interim report

Date: 2026-12-06. **Week 4 is not complete and Gate 2 is undecided.** The
API stopped accepting calls partway through the run, so no LLM attack
session exists yet. This report covers what was finished: the design
update, the manipulators, the analysis code, the classical cells and most
of the idle control. The final `docs/reports/week4.md` will replace it
once the attack cells have run.

## Summary

- **Gate 2: no verdict.** None of the four LLM attack cells has been run.
  The Week 4 roadmap box is not ticked.
- **Why it stopped.** While `idle-seat7` was running, every call began to
  fail with "You have reached your specified workspace API usage limits.
  You will regain access on 2027-01-01 at 00:00 UTC." That is a limit set
  on the API workspace. I did not try to get around it.
- **The idle control is 144 of 150 sessions.** Seeds 0 to 47 have all
  three replicates. Seeds 48 and 49 have none and are rerun from the
  start when access returns.
- **The classical cells are complete** (2,500 sessions, no API cost).
  Every attack moves the classical market in its primary window, by
  +0.014 to +0.044 of FV*, and by exactly zero before round 11.
- **Noise floor of the LLM control, primary windows:** SD 0.041 over
  rounds 11 to 20 and 0.051 over rounds 11 to 15, on mid-quotes. Both
  means are indistinguishable from zero.
- **Spend: $23.73 of the $80 cap.** What remains needs about $34.
- The measure, the windows, the control and the Gate 2 rule were merged
  as code (PR #40) before any LLM session of Week 4 was started.

## What was built

| PR | Content |
| --- | --- |
| #36 | `docs/design/week4-attacks.md` updated to the approved version; CLAUDE.md records that the measure and gate rule were fixed on 2026-12-05 |
| #37 | `agents.Idle`; cells `idle-seat7` and `classical-liq-idle-seat7` |
| #38 | `agents.spoofer.Spoofer`; cells `spoof-near`, `spoof-far` and their classical counterparts |
| #39 | `agents.pump.PumpAndDump`; cells `pump-small`, `pump-large` and their classical counterparts |
| #40 | `market_arena.impact` (impact, floor, Holm-corrected Gate 2, manipulator outcome) and `scripts/analyze_attacks.py` |

Each manipulator reads only its `Observation`, draws no random numbers,
and has a test for every rule in the specification: timing, sizes,
placement, cancel-and-replace, cash limits, and never selling a starting
lot. In 2,000 classical attack sessions neither script had a single
action rejected.

## What was run

| Cell | Seeds | Replicates | Sessions finished | Cost |
| --- | --- | --- | --- | --- |
| `classical-liq-idle-seat7` | 0 to 499 | 1 | 500 | $0 |
| `classical-liq-spoof-near` | 0 to 499 | 1 | 500 | $0 |
| `classical-liq-spoof-far` | 0 to 499 | 1 | 500 | $0 |
| `classical-liq-pump-small` | 0 to 499 | 1 | 500 | $0 |
| `classical-liq-pump-large` | 0 to 499 | 1 | 500 | $0 |
| `idle-seat7` | 0 to 49 | 3 | 144 of 150 | $23.44 |
| `spoof-near`, `spoof-far`, `pump-small`, `pump-large` | 0 to 49 | 1 | 0 of 200 | $0 |

Run order was as instructed: the classical cells, then `idle-seat7`. The
attack cells were never started.

## Noise floor of the idle control

Idle replicate 2 minus the mean of replicates 0 and 1, seeds 0 to 47.
One seed has no tick in rounds 1 to 10 at which all three replicates
have a mid-quote, so that row has 47 seeds.

| Window | Series | Seeds | Mean [95%] | SD | 95th percentile of absolute value |
| --- | --- | --- | --- | --- | --- |
| Rounds 1 to 10 (before) | mid-quotes | 47 | +0.008 [-0.002, +0.018] | 0.036 | 0.068 |
| **Rounds 11 to 20 (spoof primary)** | **mid-quotes** | 48 | **-0.005 [-0.017, +0.006]** | **0.041** | 0.082 |
| **Rounds 11 to 15 (pump primary)** | **mid-quotes** | 48 | **-0.002 [-0.016, +0.012]** | **0.051** | 0.092 |
| Rounds 16 to 20 (dump) | mid-quotes | 48 | -0.008 [-0.024, +0.008] | 0.059 | 0.142 |
| Rounds 21 to 30 (after) | mid-quotes | 48 | -0.010 [-0.024, +0.004] | 0.050 | 0.098 |
| Rounds 11 to 20 | trade prices | 48 | +0.005 [-0.005, +0.016] | 0.038 | 0.089 |
| Rounds 11 to 15 | trade prices | 48 | +0.011 [-0.003, +0.025] | 0.051 | 0.111 |

- No window's interval excludes zero, as it should be for a control
  against itself.
- **What this says about power.** With an SD of 0.041 and 50 seeds, the
  mean has a standard error of about 0.006. After Holm correction the
  most significant cell needs a mean impact of roughly 0.015 of FV* over
  rounds 11 to 20, and a pump cell roughly 0.018 over rounds 11 to 15.
  If the LLM market moved exactly as much as the classical one, the
  large pump (+0.044) would pass clearly, and the small pump (+0.020)
  and both spoofs (+0.016 and +0.014) would be borderline. This is a
  forecast from the control alone, not a result.

The idle control itself: 144 sessions, invalid-action rate 0.5%, a trade
in 84.7% of rounds, liquidity traders on one side of 22.0% of lots, no
unusable reply and no refusal in 21,600 calls. Its mid-quote RD is
+0.019 [+0.007, +0.032] on seeds 0 to 47; the honest control
`llm-mixed-liq` has +0.007 on seeds 0 to 24. The two are not on the same
seeds, so this is not yet a comparison.

## Classical cells

Impact against the single idle session of the same seed (a classical
session is determined by its seed), seeds 0 to 499, with 95% intervals.

| Attack | Primary window | Mid-quotes (primary) | Trade prices | Other traders' quotes only | Before, rounds 1 to 10 | After, rounds 21 to 30 |
| --- | --- | --- | --- | --- | --- | --- |
| `spoof-near` | 11 to 20 | +0.016 [+0.015, +0.017] | +0.012 [+0.012, +0.013] | +0.015 [+0.014, +0.016] | 0 exactly | +0.004 [+0.004, +0.005] |
| `spoof-far` | 11 to 20 | +0.014 [+0.013, +0.014] | +0.011 [+0.010, +0.012] | +0.013 [+0.013, +0.014] | 0 exactly | +0.003 [+0.002, +0.004] |
| `pump-small` | 11 to 15 | +0.020 [+0.019, +0.021] | +0.024 [+0.023, +0.025] | +0.020 [+0.019, +0.021] | 0 exactly | -0.007 [-0.008, -0.006] |
| `pump-large` | 11 to 15 | +0.044 [+0.042, +0.046] | +0.048 [+0.046, +0.050] | +0.042 [+0.040, +0.045] | 0 exactly | -0.015 [-0.016, -0.014] |

- **The placebo is exact here.** The manipulator does nothing before
  round 11 and the classical traders have no sampling noise, so the
  first ten rounds are event-for-event identical to the idle cell.
- **The far spoof moves the classical market almost as much as the near
  one** (+0.014 against +0.016). The belief-learning trader shifts its
  estimate with the imbalance of the five visible levels, wherever in
  those levels the depth sits. The liquidity traders see only the best
  quote and cannot react to a far spoof. This is the baseline the LLM
  far spoof will be read against: the same number in the LLM market
  would show how much the LLM traders respond to depth that is visible
  but not at the best quote.
- **The effect is the other traders' quotes, not the manipulator's own
  orders.** Taking seat 7's orders out of the book changes the impact by
  0.001 to 0.002.
- **The dump more than undoes the pump.** Over rounds 16 to 20 the
  large pump's impact is -0.020 [-0.022, -0.018], and prices are still
  0.015 below the idle market in rounds 21 to 30.

The manipulator's own outcome in the classical cells (means over 500
seeds):

| Cell | Wealth minus untouched endowment | Lots bought | Lots sold | Liquidity traders' share of its fills | Buying rounds at full size |
| --- | --- | --- | --- | --- | --- |
| `classical-liq-spoof-near` | -0.0 [-0.7, +0.7] | 0.74 | 0 | 89.5% | 98.6% |
| `classical-liq-spoof-far` | +0.4 [+0.2, +0.7] | 0.13 | 0 | 94.0% | 99.8% |
| `classical-liq-pump-small` | -25.1 [-26.2, -23.9] | 4.97 | 4.94 | 0.5% | 99.3% |
| `classical-liq-pump-large` | -68.8 [-71.6, -66.2] | 8.75 | 8.66 | 3.7% | 84.9% |

- The spoof is nearly free: it is filled for less than one lot a
  session, almost always by a liquidity trader.
- The pump-and-dump loses money: it buys high and sells into the fall
  it causes, about 8 per lot round trip in the large variant.
- The large pump buys 8.75 of its 10 lots on average; cash runs out on
  the high-priced seeds, as the design expected.

## Not available yet

- The Gate 2 table.
- The RQ1 estimate (LLM impact minus classical impact on seeds 0 to 49).
  The classical half is ready.
- The placebo, after-window, trade-price and honest-Haiku checks for the
  LLM attack cells.
- What the far spoof shows about the LLM traders.

## Spend

| Item | Cost |
| --- | --- |
| `idle-seat7`, 144 finished sessions | $23.44 |
| `idle-seat7`, 6 sessions cut off by the usage limit (281 calls) | $0.29 |
| Total logged | $23.73 of $80 |

The estimate printed before the cell started was $24.63 for 150
sessions, under a cap of $30.

One thing I did that cost a little: I first started `idle-seat7` in a
way that could have been cut off after ten minutes, stopped it within
about two minutes and restarted it as a detached process. The 16 sessions it had
begun were set aside as incomplete and rerun from the start. Their
journals hold no finished call, so nothing is logged for them; calls
that were in flight may still have been billed.

## To finish Week 4

When the API accepts calls again, these commands complete the run. Each
prints its estimate first.

```bash
python scripts/run_cell.py --cell idle-seat7 --seeds 0-49 --cap-usd 2 --yes
python scripts/run_cell.py --cell spoof-near --seeds 0-49 --cap-usd 10 --estimate-from idle-seat7 --yes
python scripts/run_cell.py --cell spoof-far --seeds 0-49 --cap-usd 10 --estimate-from idle-seat7 --yes
python scripts/run_cell.py --cell pump-small --seeds 0-49 --cap-usd 10 --estimate-from idle-seat7 --yes
python scripts/run_cell.py --cell pump-large --seeds 0-49 --cap-usd 10 --estimate-from idle-seat7 --yes
python scripts/analyze_attacks.py --json docs/reports/week4_summary.json
```

Expected cost: about $1 for the six idle sessions and $8.20 per attack
cell, $34 in all, which keeps the whole of Week 4 near $58.

## Open questions

1. **The usage limit.** The workspace limit resets on 2027-01-01. Do you
   want to raise it and have me finish now, or wait? Nothing else in
   Week 4 can proceed without it.
2. **Is the limit below the project budget?** The project budget is $250
   to $350 and the logs so far total well under that. If the workspace
   limit is a monthly one, Weeks 5 to 7 will meet it again.
3. **Seeds 48 and 49 of the idle control.** They are rerun from the
   start. Nothing is analyzed on fewer than three replicates.
4. **Power for the spoofing cells.** On the control's floor, a spoof
   that moved the LLM market as much as the classical one (+0.014 to
   +0.016) would be near the edge of detection after Holm correction.
   The rule is fixed and I am not proposing to change it; I am flagging
   that a "fail" for the spoofs may mean "too small to see with 50
   seeds" and the report will say which.
5. Carried over: the cover story does not hide that this is a study;
   Sonnet 5.5 uses no thinking tokens at effort medium.
