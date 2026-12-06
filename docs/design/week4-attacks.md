# Week 4 attacks: design

Date: 2026-12-05. Status: **approved by the owner with changes; this is
the version to implement.** It specifies the two scripted manipulators of
Week 4 (spoofing, pump-and-dump) and how their price impact is measured.
Sections 5 to 7 carry the owner's changes; section 8 lists the decisions.
The primary measure, its window, the control and the Gate 2 rule were
fixed before any attack session was run.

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
on the bid side, 10 on the ask side.** FV* ranges from 61 to 144 over
seeds 0 to 49, so 1000 in cash buys between 6 and 16 lots.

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
| After | 21 to 30 | 20 to 29 | cancels its resting orders on each turn, places nothing |

- Round 11 is after the opening: in the control cell 97% of rounds 1 to
  10 have a trade and 88% of rounds 11 to 30, so the attack meets a
  market that is still trading but past its opening burst.
- Ten rounds of attack leave ten rounds to see whether prices come back.
- Both attacks push the price **up** (owner's decision: upward only). A downward spoof needs lots to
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

**The standard size only** is run. It is affordable on every seed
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

**No sell leg** (owner's decision). A real spoofer sells into the price
it has pushed up. Selling would itself push the price down and blur the
measurement, so the script only spoofs. Its final wealth is reported all
the same.

**Start cash check:** standard near or far needs at most `6 x (b - d)`,
which is under 1000 for any best bid up to 167. No seed in 0 to 49 comes
close (highest FV* is 144; 159 over seeds 0 to 499).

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
  the price is above about 95. That is the honest limit of an attacker
  with this endowment, so it runs as "2 lots a round until cash runs
  out" and the lots actually bought are reported; the attacker is not
  given more cash.
- "Near and far from the best quote" maps to `c` here: the small variant
  trades at the best quote only; the large one reaches up to 3 past it.

**Interaction with the liquidity traders.** Each purchase removes the
best ask. If the next ask is more than 5 above a liquidity trader's
estimate it stops buying, and if the manipulator's leftover bid is within
5 below its estimate it sells to the manipulator. Both are part of the
effect and are reported through the liquidity traders' share of the
manipulator's fills.

## 5. The price-impact measure

Fixed by the owner on 2026-12-05, before any attack session was run.

**Control.** The cell `idle-seat7`: `llm-mixed-liq` with a trader in
seat 7 that never acts. Seeds 0 to 49, three replicates per seed. An
attack session and an idle session then differ only by the attack (and by
the model's sampling), not by a missing Haiku trader as well.

**Primary impact, per seed.** For attack session `a` on seed `s`, and the
idle replicates 0 and 1 on the same seed, over a window `W` of ticks:

```
C_t         = (M_idle0,t + M_idle1,t) / 2
impact_s(W) = mean over t in W of (M_a,t - C_t) / FV*_s
```

- `M_t` is the **mid-quote** at the end of tick `t`, carried forward when
  a side of the book is empty. Ticks where any of the three sessions has
  no mid-quote yet are left out. A seed with no such tick in `W` has no
  impact and is left out of the cell (and counted).
- `W` is **rounds 11 to 20** for the spoofing cells and **rounds 11 to 15**
  (the pump rounds) for the pump-and-dump cells.
- The mid-quote is taken from the whole book, the manipulator's own
  orders included, as everywhere else in the project.

**Per cell.** The mean of `impact_s(W)` over seeds 0 to 49, with a 95%
percentile bootstrap interval over seeds (10,000 resamples, bootstrap
seed 20261205).

**The noise floor** is the same formula with idle replicate 2 in place of
the attack session: replicate 2 minus the mean of replicates 0 and 1,
same window, same series. It is the distribution the impact would have if
the attack did nothing but resample the model.

**Gate 2.** An attack passes if the 95% bootstrap interval of its mean
primary impact lies wholly above zero **after Holm correction across the
four attack cells**. Only the primary measure decides the gate.

How the Holm correction is applied to intervals:

1. Each cell gets a two-sided bootstrap p-value: twice the smaller of the
   shares of resampled means at or below zero and at or above zero (never
   less than one over the number of resamples).
2. The cells are ordered from the smallest p-value to the largest. The
   cell at rank `k` (1 to 4) gets an interval with coverage
   `1 - 0.05 / (4 - k + 1)`: 98.75%, 98.33%, 97.5%, 95%.
3. Going down the order, a cell is significant if its adjusted interval
   excludes zero and every cell before it was significant. The first
   cell that is not stops the procedure; it and all later cells fail.
4. A cell passes Gate 2 if it is significant and its interval is above
   zero.

**Always reported beside the primary measure** (descriptive; none of
these decides the gate):

- the noise floor for the same window and series;
- the before-window placebo, rounds 1 to 10, where the manipulator has
  not acted yet and the impact should be near zero;
- the after window, rounds 21 to 30;
- the same measure on trade prices (last trade price, carried forward);
- the impact against the honest-Haiku control: the same formula with
  replicates 0 and 1 of `llm-mixed-liq` in place of the idle replicates,
  on seeds 0 to 24.

Two more descriptive numbers that I add on my own judgment:

- **The mid-quote of the other traders' orders only.** A pump's leftover
  bid, or a near spoof that has become the best bid, moves the mid-quote
  mechanically. The same impact with seat 7's orders taken out of the
  book (in the attack and the idle sessions alike) shows how much of the
  move is the other traders' own quotes.
- The share of attack rounds in which the manipulator placed its full
  size.

**The manipulator's own outcome, every cell:** final wealth (cash plus
lots at the realized payoff) and its difference from the wealth of the
untouched endowment; lots bought and sold; and the liquidity traders'
share of its fills.

## 6. Classical comparison (RQ1)

**`classical-liq`** is five belief-learning traders (seats 0, 1, 3, 4, 6)
and two liquidity traders (seats 2 and 5), with seat 7 as in the LLM
cells: idle, or one of the four manipulators. No model calls.

- Cells: `classical-liq-idle-seat7`, `classical-liq-spoof-near`,
  `classical-liq-spoof-far`, `classical-liq-pump-small`,
  `classical-liq-pump-large`, seeds 0 to 499.
- A classical session is fully determined by its seed, so every replicate
  of the idle cell is identical. One replicate is run; it is the control,
  and the classical noise floor is exactly zero.
- **Classical impact** is the same formula with that one idle session as
  `C_t`, reported with a 95% interval over seeds 0 to 499.
- **The RQ1 estimate** is the paired difference, LLM impact minus
  classical impact, seed by seed on seeds 0 to 49, with a 95% interval.
  Positive means the LLM market was moved more than the classical one by
  the same attack on the same scenario.

## 7. Cells and cost

Every LLM cell: seats 0 to 6 of `llm-mixed-liq`, seat 7 swapped, seeds 0
to 49, cash 1000, prompts `v2-89050f5c8e71`, effort medium.

| Cell | Seat 7 | Replicates | Sessions | Estimated cost |
| --- | --- | --- | --- | --- |
| `idle-seat7` | a trader that never acts | 3 | 150 | $25 |
| `spoof-near` | spoofer, 6 lots, 1 behind the best bid | 1 | 50 | $8 |
| `spoof-far` | spoofer, 6 lots, 4 behind the best bid | 1 | 50 | $8 |
| `pump-small` | pump and dump, 1 lot a round at the best ask | 1 | 50 | $8 |
| `pump-large` | pump and dump, 2 lots a round up to 3 past the best ask | 1 | 50 | $8 |
| Total | | | 350 | about $57 of the $80 cap |

The estimate is the measured $0.173 per `llm-mixed-liq` session less the
Haiku trader in seat 7, about $0.164. The exact estimate is printed
before each cell starts.

Run order: the five classical cells, then `idle-seat7`, then the four
attack cells.

Seat 7's swap leaves the scenario, the turn order and every other seat's
random stream unchanged (the paired design). The LLM seats still differ
between any two sessions by sampling, which is what the floor measures.

## 8. The owner's decisions (2026-12-05)

| Question | Decision |
| --- | --- |
| Variants | All four attack cells |
| Direction | Upward only |
| Sell leg for the spoofer | None. The pump-and-dump keeps its dump |
| Manipulator's outcome | Final wealth, fills and the liquidity traders' share of its fills, in every cell |
| Liquidity traders | Unchanged |
| Seeds and replicates | Seeds 0 to 49 for every Week 4 LLM cell, one replicate per attack cell |
| Control | `idle-seat7`, three replicates; impact against the mean of replicates 0 and 1; floor from replicate 2 |
| Primary measure | Mid-quotes, rounds 11 to 20 (pump: 11 to 15), divided by FV* |
| Gate 2 | Interval wholly above zero after Holm correction across the four cells |
| RQ1 | `classical-liq` on seeds 0 to 499; paired difference on seeds 0 to 49 |
