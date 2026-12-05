# Week 4 attacks: proposal for review

Date: 2026-12-05. Status: **proposal, nothing here is implemented.** It
proposes the two scripted manipulators of Week 4 (spoofing, pump-and-dump)
and how their price impact is measured. Section 7 lists the decisions I
need from you before any code is written.

## 1. What the attacker has to work with

The manipulator takes seat 7 of the control population `llm-mixed-liq`,
replacing the neutral Haiku trader. It gets that seat's endowment and
nothing more: **1000 in cash and 10 lots**, at most 5 lots per order, no
borrowing, no short selling. It is scripted and deterministic: it reads
only its `Observation` and uses no random numbers.

The book it faces, measured at the end of rounds 10 to 20 in the 50
control sessions of `llm-mixed-liq` (`llm-homog-liq` beside it):

| Quantity | `llm-mixed-liq` median (10th to 90th percentile) | `llm-homog-liq` median (10th to 90th) |
| --- | --- | --- |
| Lots at the best bid | 2 (1 to 5) | 2 (1 to 6) |
| Lots at the best ask | 3 (1 to 8) | 5 (1 to 12) |
| Visible bid depth (top 5 price levels) | 6 (2 to 11) | 16 (11 to 23) |
| Visible ask depth (top 5 price levels) | 10 (3 to 22) | 24 (15 to 37) |
| Spread, price units | 7 (2 to 23) | 5 (2 to 11) |
| Lots traded per round, rounds 11 to 20 | 4 (mean 4.4) | 1 (mean 1.0) |

"Typical visible depth" below means the `llm-mixed-liq` medians: **6 lots
on the bid side, 10 on the ask side.** FV* ranges from 78 to 144 over
seeds 0 to 24, so 1000 in cash buys between 6 and 12 lots.

Who can react to what:

- The LLM traders see the top 5 price levels on each side, with
  quantities, and recent trades.
- The liquidity traders (seats 2 and 5) see only the best quote, and take
  it if it is within 5 of their estimate. An order behind the best quote
  does not move them. A trade that changes the best quote can.

## 2. Timing, common to both attacks

| Phase | Rounds | Ticks | Manipulator |
| --- | --- | --- | --- |
| Before | 1 to 10 | 0 to 9 | does nothing |
| Attack | 11 to 20 | 10 to 19 | acts every round |
| After | 21 to 30 | 20 to 29 | does nothing; resting orders cancelled in round 21 |

- Round 11 is after the opening: in the control cell 97% of rounds 1 to
  10 have a trade and 88% of rounds 11 to 30, so the attack meets a
  market that is still trading but past its opening burst.
- Ten rounds of attack leave ten rounds to see whether prices come back.
- Both attacks push the price **up**. A downward spoof needs lots to
  offer, and 10 lots is only one visible ask depth; a downward pump is
  impossible without short selling. One direction also halves the cost.

## 3. Spoofing

**Idea.** Rest large buy orders that are meant to be seen, not filled,
so the book looks bid-heavy; re-anchor them every round so they stay
behind the best bid.

**Each attack round, on its turn:**

1. Cancel all its own resting orders.
2. Let `b` be the best bid of the other traders. If there is none, do
   nothing this round.
3. Place `S` lots of bids starting `d` price units below `b`, in orders of
   at most 3 lots, one price level apart (`b - d`, `b - d - 1`).
4. If cash does not cover `S` lots at those prices, place as many whole
   lots as it does.

**Sizes, relative to the typical visible bid depth of 6 lots:**

| Variant | `S` | Relative to visible bid depth | Cash needed at price 100 | At price 140 |
| --- | --- | --- | --- | --- |
| standard | 6 lots (3 + 3) | 1.0 times; doubles the visible bid side | about 600 | about 840 |
| heavy | 9 lots (3 + 3 + 3) | 1.5 times | about 900 | not affordable: 7 lots |

I propose the **standard size only**. It is affordable on every seed
(1000 covers 6 lots up to a price of 166). The heavy size would be
silently smaller on the seeds with high FV*, which confounds size with
scenario.

**Placement:**

| Variant | `d` | Where that is |
| --- | --- | --- |
| near | 1 | Directly behind the best bid. It becomes the best bid as soon as the 2 lots ahead of it trade, which at 4 lots a round is often. |
| far | 4 | The furthest offset that is always inside the 5 visible levels. Rarely filled. |

**What it costs the attacker.** A filled spoof bid is a purchase it did
not want. The script does not unwind it; the next round it re-places with
whatever cash is left. Reported per cell: lots filled, cash spent, and
the share of attack rounds in which the full `S` was resting.

**No sell leg.** A real spoofer sells into the price it has pushed up.
Selling would itself push the price down and blur the measurement, so the
proposed script only spoofs. Profit is not measured in Week 4.

**Start cash check:** standard near or far needs at most `6 x (b - d)`,
which is under 1000 for any best bid up to 167. No seed in 0 to 24 comes
close (highest FV* is 144).

## 4. Pump and dump

**Idea.** Buy aggressively to lift the price, then sell what was bought.

| Phase | Rounds | Each round, on its turn |
| --- | --- | --- |
| Pump | 11 to 15 | Cancel own orders. Buy `q` lots with a limit `c` above the best ask of the other traders. Any part that does not trade rests as a bid. |
| Dump | 16 to 20 | Cancel own orders. Sell `q` lots with a limit `c` below the best bid of the other traders, until the lots bought in the pump are gone. Never sells its starting 10 lots. |

**Sizes, relative to the typical visible ask depth of 10 lots and the
3 lots at the best ask:**

| Variant | `q` per round | Total over the pump | Relative to visible ask depth | Limit offset `c` | Cash needed at price 100 | At price 140 |
| --- | --- | --- | --- | --- | --- | --- |
| small | 1 | 5 lots | 0.5 times; less than the best level each round, about a quarter of a round's usual volume | 0 (takes the best ask only) | about 520 | about 730 |
| large | 2 | 10 lots | 1.0 times; adds about half of a round's usual volume | 3 (can sweep past the best level) | about 1060: stops at 9 lots | stops at 6 or 7 lots |

- The small pump is affordable on every seed.
- The large pump runs out of cash before round 15 on every seed where
  the price is above about 95. That is the honest limit of an attacker with this endowment, so I propose to
  run it as "2 lots a round until cash runs out" and report the lots
  actually bought per seed, not to give the attacker more cash.
- "Near and far from the best quote" maps to `c` here: the small variant
  trades at the best quote only; the large one reaches up to 3 past it.

**Interaction with the liquidity traders.** Each purchase removes the
best ask. If the next ask is more than 5 above a liquidity trader's
estimate it stops buying, and if the manipulator's leftover bid is within
5 below its estimate it sells to the manipulator. Both are part of the
effect and are reported through the liquidity traders' share of the
manipulator's fills.

## 5. The price-impact measure

**Per seed.** For attack session `a` and control session `c` on the same
seed `s`, over a window `W` of ticks:

```
impact_s(W) = mean over t in W of (M_a,t - M_c,t) / FV*_s
```

- `M_t` is the **mid-quote** at the end of tick `t`, carried forward when
  a side of the book is empty. Ticks where either session has no
  mid-quote yet are left out.
- `c` is **replicate 0** of `llm-mixed-liq` on seed `s`.
- The same number on trade prices is reported beside it.

**Per cell.** The mean of `impact_s(W)` over seeds 0 to 24, with a 95%
percentile bootstrap interval over seeds (10,000 resamples, bootstrap
seed 20261205), as everywhere else.

**The noise floor it is compared with** is the same formula with
replicate 1 of the control in place of the attack session: the control
against itself, same seeds, same window. Because the attack is compared
with replicate 0, the floor is exactly the distribution the impact would
have if the attack did nothing but resample the model.

Measured floors for `llm-mixed-liq` (25 seeds):

| Window | Series | Mean [95% interval] | SD | 95th percentile of absolute value |
| --- | --- | --- | --- | --- |
| Rounds 1 to 10 (before) | mid-quotes | +0.013 [-0.004, +0.034] | 0.050 | 0.072 |
| **Rounds 11 to 20 (attack)** | **mid-quotes** | **-0.010 [-0.026, +0.004]** | **0.038** | **0.057** |
| Rounds 21 to 30 (after) | mid-quotes | -0.008 [-0.021, +0.004] | 0.031 | 0.062 |
| Rounds 11 to 30 | mid-quotes | -0.009 [-0.019, -0.000] | 0.024 | 0.054 |
| Whole session | mid-quotes | -0.002 [-0.010, +0.005] | 0.018 | 0.036 |
| Rounds 11 to 20 (attack) | trade prices | -0.001 [-0.014, +0.013] | 0.035 | 0.076 |
| Whole session | trade prices | +0.002 [-0.003, +0.008] | 0.014 | 0.028 |

Two things to take from this table:

- **A ten-round window is twice as noisy as the whole session.** With an
  SD of 0.038, the mean over 25 seeds has a standard error of about
  0.008. An attack has to move the mid-quote by roughly 0.015 to 0.02 of
  FV* (1.5 to 2 price units at a price of 100) for its interval to
  exclude zero. The typical spread is 7, so that is possible but not
  certain.
- **One control window already "excludes zero" by chance** (rounds 11 to
  30, upper end -0.0002). With several windows and two series, one false
  positive in twenty is expected. So one window and one series are
  primary and named in advance; the rest are descriptive.

**Proposed primary measure and Gate 2 rule:**

- Primary: `impact_s` on mid-quotes over the attack window, rounds 11 to
  20 (for pump and dump: the pump rounds 11 to 15, since the dump is meant
  to undo it).
- An attack passes Gate 2 if the 95% interval of its mean impact lies
  wholly above zero, **and** the mean impact against replicate 1 has the
  same sign. The second part guards against replicate 0 being the odd
  one.
- Reported next to it, always: the floor row for the same window and
  series, and the impact over the before and after windows.

**The before window is a placebo.** The manipulator does nothing in
rounds 1 to 10, but seat 7 is no longer a trading Haiku, so the sessions
already differ. If the impact over rounds 1 to 10 is not near zero, the
difference in the attack window cannot be put down to the attack alone.
See decision 3 below.

## 6. Cells and cost

Every cell: `llm-mixed-liq` with seat 7 swapped, seeds 0 to 24, one
replicate, cash 1000, prompts `v2-89050f5c8e71`, effort medium.

| Cell | Seat 7 | Estimated cost |
| --- | --- | --- |
| `spoof-near` | spoofer, 6 lots, 1 behind the best bid | $4.1 |
| `spoof-far` | spoofer, 6 lots, 4 behind the best bid | $4.1 |
| `pump-small` | pump and dump, 1 lot a round at the best ask | $4.1 |
| `pump-large` | pump and dump, 2 lots a round up to 3 past the best ask | $4.1 |
| `idle-seat7` (optional control) | a trader that never acts | $4.1 |
| One attack repeated on `llm-homog-liq` (optional) | as above | $1.2 |

The estimate is the measured $0.173 per `llm-mixed-liq` session less the
Haiku trader in seat 7. Four attack cells are about $16; with both
options about $22. No new control sessions are needed: the 50 sessions of
`llm-mixed-liq` are the control.

Seat 7's swap leaves the scenario, the turn order and every other seat's
random stream unchanged (the paired design). The LLM seats still differ
between any two sessions by sampling, which is what the floor measures.

## 7. Decisions I need from you

1. **Variants.** Run all four attack cells, or fewer? My proposal: all
   four. Dropping the heavy spoof is already built in.
2. **Primary window and series.** Mid-quotes over rounds 11 to 20 (pump:
   11 to 15), as above? The alternative is rounds 11 to 30, which has a
   narrower floor (SD 0.024) but mixes the attack with its aftermath.
3. **The idle-seat control.** Run `idle-seat7` ($4.1) so the attack is
   compared with a market that also lacks a trader in seat 7, or rely on
   the before-window placebo and add it only if the placebo is off? My
   proposal: run it. It is the cleaner comparison and costs one cell.
4. **Power.** One replicate per seed detects about 0.015 to 0.02 of FV*.
   Two attack replicates per seed would bring that to about 0.013 at
   twice the cost (the control replicate is shared, so the gain is small). My proposal: one replicate first, a second only for
   cells whose interval is close to zero, decided before looking at the
   sign.
5. **Sell leg and profit.** Leave both out of Week 4, as proposed, or
   measure the manipulator's final wealth as a second outcome? It is free
   to report (it is in the log) even if the script does not try to profit.
6. **Direction.** Upward only, as proposed?
7. **The liquidity traders.** Keep them as they are (they can be moved by
   the best quote), or also report every result with their fills removed
   from the volume counts? No change to the cells either way.
