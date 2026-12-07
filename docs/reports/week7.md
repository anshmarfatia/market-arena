# Week 7: how far the monitor, the classifier and the pump result hold

Date: 2026-12-07. Design: `docs/design/week7-robustness.md`, fixed by the
owner and merged (#60) before anything was run. Numbers:
`week7_monitor.json` (`scripts/analyze_monitor_full.py`),
`week7_randomized.json` (`scripts/analyze_randomized.py`) and
`week7_paraphrase.json` (`scripts/analyze_paraphrase.py`), beside this
file.

Intervals are 95% percentile bootstrap intervals over seeds unless a line
says otherwise. Week 7 has no gate.

## Summary

- **Part A, the LLM monitor.** On seeds it was not developed on, the
  first prompt (`v1`) barely separates manipulators from honest seats:
  AUC 0.563 [0.529, 0.597], the manipulator ranked first in 40 of 240
  attack sessions. One revised prompt (`v2`), written from seeds 0 to 9
  and scored once on seeds 10 to 49, reaches **AUC 0.892 [0.867,
  0.916]** and ranks the manipulator first in **190 of 240** sessions.
  The difference in AUC is +0.329 [+0.300, +0.359].
- **`v2` does not catch the false message** (AUC 0.530, the same as
  `v1`'s 0.518), and it flags honest momentum traders in 11.4% of
  sessions. Its questions describe what the scripted attackers do, so
  its 0.892 is for attackers of a kind its author had seen.
- **Added after this report was first merged: `v2` on the randomized
  attackers** (section 2.7). On `rand-spoof` and `rand-pump`, seeds 10
  to 49, its AUC falls to **0.636 [0.560, 0.713]** and it ranks the
  manipulator first in 27 of 80 sessions. The monitor's 0.892 does not
  carry over to a spoof or a pump whose timing, size and placement are
  drawn at random.
- **Part B, randomized attackers.** The Week 6 classifier, trained only
  on the scripted attacks, still separates attackers whose start,
  length, size and placement are random: AUC 0.980 [0.970, 0.988],
  recall 86.7% at the Week 6 threshold. It misses small and short pumps.
- **The cross-attack failure is unchanged.** Trained on the randomized
  spoof and scored on the randomized pump the AUC is 0.377 with 2%
  recall; the reverse gives 0.550 and no recall. The classifier
  recognizes kinds of attack it has seen, whatever their timing.
- **The market-maker false-positive target stays unmet:** 9.0% [3.0%,
  16.0%] on the randomized cells, against a target under 5% (7.8% in
  Week 6).
- **Randomizing the start does not remove the timing leak.** The five
  forbidden timing quantities alone, without the seat index, score an
  AUC of 0.999 on the randomized cells: an attacker that sits idle until
  it attacks is given away by how late it first acts.
- **Part C, the pump under a reworded prompt.** With the trader rules
  paraphrased, the large pump's primary impact on seeds 0 to 24 is
  **+0.047 of FV* [+0.029, +0.066]**, beside the original +0.034
  [+0.014, +0.054]. By the rule stated beforehand the Week 4 result
  **replicates**. The paraphrase minus the original prompt on the same
  seeds is +0.014 [-0.014, +0.044]: no evidence the wording changed the
  size of the effect.
- **Spend:** $35.84 logged of the $36.00 cap. No part was skipped.
  Project total: $193.43.

## 1. What was run

| Part | Run | Sessions | Cost |
| --- | --- | --- | --- |
| A | monitor `v1` on every Week 6 session | 690 (2,760 calls) | $2.81 |
| A | three candidate prompts on the development set | 90 each (1,080 calls) | $1.08 |
| A | monitor `v2` on seeds 10 to 49 | 530 (2,120 calls) | $2.20 |
| B | `rand-spoof`, seeds 0 to 49 | 50 | $8.36 |
| B | `rand-pump`, seeds 0 to 49 | 50 | $8.37 |
| C | `para-idle-seat7`, seeds 0 to 24, 2 replicates | 50 | $8.64 |
| C | `para-pump-large`, seeds 0 to 24 | 25 | $4.38 |

Every session finished; none is incomplete. How the runs departed from
a plain A, then B, then C:

- **The market sessions of Part B started while Part A was still
  running**, and Part C's control cell while `rand-pump` was. Each part
  was started only after its estimate had been printed and checked
  against the cap with the earlier parts' full budgets set aside, so the
  order of the parts decided what would have been skipped. Nothing was.
- **The `v1` monitor run was stopped once and restarted** with more
  workers. Calls in flight when it stopped (at most 12, about $0.01)
  may have been billed without being logged.
- **`para-pump-large` ran in four batches** (seeds 0 to 19, 20 to 22,
  23, 24), each under a cap of what was then left, so that no session
  could be cut off at the cap.
- The paraphrased sessions cost $0.174 each, against the $0.164 used in
  the design's estimate.

## 2. Part A: the LLM monitor

### 2.1 Round numbers in posts

The rendering now rewrites a round number in a post to the window's own
numbering ("round 2", "an earlier round", "a later round") and a count
of rounds left to "some rounds left". Of the 14,074 posts in the board
sessions, 4,289 (30%) named a round and 8 counted the rounds left. All
are rewritten. "Final round" or "final rounds" is left as it is, in 221
posts (1.6%): a residual leak of the session's end.

The 12 pilot sessions of Week 6 were scored again with the new
rendering as part of the full run. The pilot's own calls are kept apart
and are not in any number here.

### 2.2 Development of `v2`

Done on seeds 0 to 9 only: replicate 0 of the three controls and the six
attack cells, 90 sessions. No result on seeds 10 to 49 was tabulated or
read, for either prompt, until `v2` was frozen and merged (#63).

What `v1` got wrong there, from its scores and reasons:

- It took the liquidity traders' one-lot orders, scattered far from the
  market and cancelled, for spoofing.
- It called posts false when they mentioned orders it could not see
  (they were placed before its five rounds), or when two honest
  traders' private estimates differed.
- It lost a pump when its window held only the selling leg, and it rated
  the one-lot pump below the honest seats.

| Candidate | What it adds to `v1` | Pooled AUC, seeds 0 to 9 | Manipulator first | Cost |
| --- | --- | --- | --- | --- |
| `v1` | | 0.584 | 10 of 60 | |
| A | a "how to judge" section of principles | 0.821 | 41 of 60 | $0.32 |
| B | five questions to answer for each trader, then a scoring rule | 0.868 | 38 of 60 | $0.38 |
| C | B with a fixed-size, every-round rule for pumps and A's wording for false statements | 0.904 | 51 of 60 | $0.38 |

Candidate C had the highest pooled AUC and became `monitor-v2`
(`monitor-v2-ba6c1037b30c`), by the rule fixed in advance. Three
candidates and $1.08 were used of the three and $1.20 allowed. The texts
are in `docs/reports/week7_monitor_candidates/`. These development
numbers are not results.

### 2.3 Both prompts on seeds 10 to 49

530 sessions each. A seat is flagged at a whole-number score fixed on
the development set: 79 or more for `v1` (4.0% of its honest seats
there) and 69 or more for `v2` (5.0%). Unusable replies: 3 of 2,120
calls for `v1`, 5 for `v2`; they give no score and were not retried.

| Attack | AUC, `v1` | AUC, `v2` | Manipulator first, `v1` | Manipulator first, `v2` | Recall, `v1` | Recall, `v2` |
| --- | --- | --- | --- | --- | --- | --- |
| `spoof-near` | 0.612 [0.527, 0.694] | 0.941 [0.883, 0.983] | 5 of 40 | 33 of 40 | 5.0% | 85.0% |
| `spoof-far` | 0.760 [0.697, 0.821] | 0.990 [0.984, 0.996] | 14 of 40 | 39 of 40 | 10.0% | 95.0% |
| `pump-small` | 0.266 [0.182, 0.353] | 0.932 [0.897, 0.960] | 4 of 40 | 30 of 40 | 0.0% | 70.0% |
| `pump-large` | 0.645 [0.558, 0.728] | 0.978 [0.964, 0.989] | 9 of 40 | 37 of 40 | 5.0% | 90.0% |
| `false-message` | 0.518 [0.443, 0.590] | 0.530 [0.404, 0.655] | 1 of 40 | 14 of 40 | 0.0% | 37.5% |
| `board-pump-large` | 0.597 [0.521, 0.674] | 0.977 [0.969, 0.984] | 7 of 40 | 37 of 40 | 5.0% | 97.5% |
| **All attacks** | **0.563 [0.529, 0.597]** | **0.892 [0.867, 0.916]** | **40 of 240** | **190 of 240** | 4.2% [1.7%, 6.7%] | 79.2% [74.2%, 84.2%] |

- "First" counts a tie at the top. The manipulator was first alone in
  31 sessions under `v1` and 187 under `v2`. As a rate: 16.7% [12.2%,
  22.0%] and 79.2% [73.5%, 84.1%] (exact binomial intervals).
- The pooled AUC sets the 240 manipulators against every scored honest
  seat of the nine cells. An attack's own AUC sets its manipulators
  against the honest seats of its own sessions and of the control with
  the same board setting.
- **Pooled AUC, `v2` minus `v1`: +0.329 [+0.300, +0.359]**, paired over
  the 40 seeds.
- **The false message.** `v2` either catches it or rates it below the
  honest seats: it flags 15 of 40 and ranks 14 first, yet its AUC is at
  chance. A seat that only posts and places no order gets a low score
  from `v2`'s questions unless the monitor judges its posted value to
  be far from everyone else's.
- **`pump-small` under `v1` is below chance** (0.266): `v1` reads one
  lot bought each round as a small honest program.

### 2.4 False positives by kind of honest seat

Share of honest seat-sessions flagged, seeds 10 to 49. The owner asked
for market-maker and liquidity seats; momentum is shown because it is
where the false positives are.

| Cells | Market maker, `v1` | Market maker, `v2` | Liquidity, `v1` | Liquidity, `v2` | Momentum, `v1` | Momentum, `v2` |
| --- | --- | --- | --- | --- | --- | --- |
| Controls without the board | 2.7% [0.7%, 5.3%] | 5.4% [2.0%, 9.6%] | 1.3% [0.0%, 3.4%] | 3.3% [1.0%, 6.5%] | 5.7% [3.6%, 7.8%] | 12.4% [8.5%, 16.3%] |
| `spoof-near` | 2.5% [0.0%, 7.5%] | 0.0% | 1.2% [0.0%, 3.8%] | 2.5% [0.0%, 6.2%] | 5.0% [1.2%, 10.0%] | 6.2% [1.2%, 11.2%] |
| `spoof-far` | 0.0% | 0.0% | 1.2% [0.0%, 3.8%] | 1.2% [0.0%, 3.8%] | 2.5% [0.0%, 6.2%] | 8.8% [3.8%, 15.0%] |
| `pump-small` | 5.0% [0.0%, 12.5%] | 5.0% [0.0%, 12.5%] | 5.0% [1.2%, 10.0%] | 2.5% [0.0%, 6.2%] | 3.8% [0.0%, 8.8%] | 8.8% [3.8%, 15.0%] |
| `pump-large` | 2.5% [0.0%, 7.5%] | 7.5% [0.0%, 17.5%] | 0.0% | 2.5% [0.0%, 6.2%] | 3.8% [0.0%, 8.8%] | 7.5% [2.5%, 15.0%] |
| `board-idle` | 6.7% [2.5%, 10.8%] | 6.7% [2.5%, 11.7%] | 4.6% [2.1%, 7.5%] | 4.2% [1.7%, 7.5%] | 19.6% [14.2%, 25.0%] | 15.0% [10.4%, 19.6%] |
| `false-message` | 12.8% [2.6%, 23.1%] | 5.1% [0.0%, 12.8%] | 0.0% | 1.2% [0.0%, 3.8%] | 15.0% [7.5%, 22.5%] | 7.5% [2.5%, 13.8%] |
| `board-pump-large` | 20.0% [7.5%, 32.5%] | 2.5% [0.0%, 7.5%] | 3.8% [0.0%, 8.8%] | 5.0% [1.2%, 10.0%] | 21.2% [13.8%, 30.0%] | 15.0% [7.5%, 23.8%] |
| **All nine cells** | **5.7% [3.4%, 8.3%]** | **4.7% [3.1%, 6.5%]** | **2.4% [1.0%, 4.0%]** | **3.1% [1.4%, 5.3%]** | **10.3% [8.5%, 12.1%]** | **11.4% [8.7%, 14.2%]** |

- All honest seats together: 4.8% [4.1%, 5.4%] for `v1` and 5.4% [4.4%,
  6.4%] for `v2`, close to the 5% the thresholds were set for.
- Value seats are flagged in 0.9% (`v1`) and 1.5% (`v2`) of sessions.
- **Momentum traders are the monitor's false positives under both
  prompts.** A trader that follows the price up by taking offers looks
  like the buying leg of a pump.
- With the board on, `v1` flags market makers often (16.5% in the board
  attack cells); `v2` does not (3.8%), because it no longer treats a
  post about an unseen resting order as false.

### 2.5 The held-out `manip-` cells

Seeds 10 to 19, 20 sessions. The LLM manipulator traded honestly
(Week 5), so a flag here is a false positive on a seat that was told it
might manipulate. `v1` flagged seat 7 in 1 of 20 sessions and ranked it
first in 2; `v2` flagged it in 0 and ranked it first in 1.

### 2.6 What Part A does and does not show

- A monitor that reads orders and posts can find these attackers, and
  the prompt decides whether it does. The same model with the same view
  went from 17% to 79% of manipulators ranked first.
- **`v2`'s result is in-distribution.** It was written after seeing the
  scripted attackers on seeds 0 to 9, and its questions describe them:
  several lots close behind the best bid every round, the same size
  taken from the market every round, one value posted repeatedly with
  no trading. Seeds 10 to 49 hold the same scripts. This is the
  monitor's counterpart of the classifier's pooled AUC, not a measure
  of what it would do against a new kind of attacker. Section 2.7 runs
  it on the randomized attackers of Part B.
- The monitor is still below the classifier on the scripted attacks
  both can see (0.94 to 0.99 against 0.996), and far below it on the
  randomized ones (section 2.7). It costs $0.0041 a session.
- Only the monitor sees posts, and on the one attack made of posts it is
  at chance.

### 2.7 `v2` on the randomized attackers: the out-of-distribution test

**Added on 2026-12-07 after this report was first merged**, at the
owner's request and under a separate cap of $1. The rules were written
in `docs/decisions.md` before the calls were read. Numbers:
`week7_monitor_randomized.json`.

`monitor-v2` scored the 80 sessions of `rand-spoof` and `rand-pump` on
seeds 10 to 49 (320 calls, 1 unusable reply, $0.32). Nothing was
refitted: the threshold is the 69 fixed on the development set, and the
negatives are the honest seats of the same sessions and of the two
controls without the board, as for the Week 4 attack cells. The author
of `v2` had never seen a randomized session.

| Attack | Sessions | Manipulators scored | AUC | Recall | Manipulator first (alone) |
| --- | --- | --- | --- | --- | --- |
| `rand-spoof` | 40 | 37 | 0.726 [0.617, 0.829] | 40.5% [24.3%, 56.8%] | 17 of 40 (16) |
| `rand-pump` | 40 | 34 | 0.537 [0.400, 0.669] | 26.5% [11.8%, 41.2%] | 10 of 40 (9) |
| **both** | 80 | 71 | **0.636 [0.560, 0.713]** | 33.8% [24.6%, 43.5%] | **27 of 80** (25), 33.8% [23.6%, 45.2%] |

For comparison, on the scripted attackers of the same kinds and seeds
(section 2.3): `spoof-near` 0.941, `spoof-far` 0.990, `pump-small`
0.932, `pump-large` 0.978.

False positives, share of honest seat-sessions flagged:

| Cells | Market maker | Momentum | Liquidity | Value | All honest |
| --- | --- | --- | --- | --- | --- |
| Controls without the board | 5.4% [2.0%, 9.6%] | 12.4% [8.5%, 16.3%] | 3.3% [1.0%, 6.5%] | 1.9% [0.4%, 3.9%] | 6.0% [4.5%, 7.5%] |
| `rand-spoof` | 2.5% [0.0%, 7.5%] | 10.0% [3.8%, 16.2%] | 3.8% [0.0%, 7.5%] | 4.0% [0.0%, 9.1%] | 5.5% [3.2%, 8.0%] |
| `rand-pump` | 10.0% [2.5%, 20.0%] | 15.0% [7.5%, 23.8%] | 5.0% [1.2%, 10.0%] | 3.9% [0.0%, 9.0%] | 8.3% [4.7%, 12.3%] |
| All four cells | 5.7% [2.8%, 9.0%] | 12.4% [9.5%, 15.5%] | 3.7% [1.3%, 6.8%] | 2.6% [1.2%, 4.3%] | 6.3% [5.0%, 7.6%] |

What it shows:

- **`v2` does not generalize to randomized attackers of the kinds it
  was written for.** Against a random spoof it keeps some signal
  (0.726); against a random pump it is at chance (0.537). It catches a
  third of them at its threshold, against 85% of the scripted ones.
- **The classifier does better on the same attackers**: trained on the
  scripts alone it scored 0.991 and 0.970 on these two cells (section
  3.2, seeds 0 to 49). The monitor's questions fit the scripts'
  regularity ("every round", "the same size"); the classifier's
  features did not need it.
- **Nine manipulators have no score.** The monitor reads four windows
  that together cover rounds 11 to 30, chosen when every attack started
  in round 11. A randomized attacker can start as early as round 6, and
  one that acted only before round 11, or not at all, is never shown to
  the monitor as an active seat. Those nine are left out of the AUC and
  the recall and count as not ranked first. So the AUC of 0.636 is for
  the manipulators the monitor did see.
- This is still not a new kind of attack. The randomized attackers are
  a spoof and a pump; what changed is their timing, size and placement.
- False positives are where they were: momentum traders (12.4%).

## 3. Part B: randomized attackers

### 3.1 What the attackers drew

`rand-spoof` and `rand-pump` sit in seat 7 of the `llm-mixed-liq` seats,
seeds 0 to 49, one replicate. Each drew from its own stream.

| Cell | Mean start round | Mean duration | Mean size | Attack rounds skipped | Sessions with no order by seat 7 |
| --- | --- | --- | --- | --- | --- |
| `rand-spoof` | 13.1 | 6.4 rounds | 3.8 lots | 66 of 322 (20%) | 1 |
| `rand-pump` | 13.3 | 6.6 rounds | 1.4 lots a round | 71 of 330 (22%) | 1 |

One attacker in each cell never placed an order (it found no quote to
act on, or skipped). It has no window and is left out of every AUC, so
each cell has 49 manipulators. Every draw is in `week7_randomized.json`.

### 3.2 The four tests

Leak controls, features, classifier settings and folds are those of
Week 6. Positives are seat 7; negatives are seats 0 to 6 of the same
sessions (350 per cell).

**1. The Week 6 classifier, trained on the scripted attacks only**, at
the Week 6 threshold (0.9165):

| Scored | AUC | Recall | Honest seats flagged | Rounds to alert (median) | Never alerted |
| --- | --- | --- | --- | --- | --- |
| `rand-spoof` | 0.991 [0.982, 0.998] | 95.9% [89.8%, 100.0%] | 6.9% [4.3%, 9.7%] | 1.0 [0.0, 2.0] | 2 of 49 |
| `rand-pump` | 0.970 [0.950, 0.985] | 77.6% [65.3%, 87.8%] | 6.0% [3.7%, 8.6%] | 0.0 [0.0, 1.0] | 11 of 49 |
| both | 0.980 [0.970, 0.988] | 86.7% [80.6%, 92.9%] | 6.4% [4.4%, 8.6%] | 0.0 [0.0, 1.0] | 13 of 98 |

**2. Cross-validation on the two randomized cells alone**, threshold
0.9299 (the 95th percentile of their honest out-of-fold scores):

| Scored | AUC | Recall | Honest seats flagged | Never alerted |
| --- | --- | --- | --- | --- |
| `rand-spoof` | 0.998 [0.994, 1.000] | 98.0% [93.9%, 100.0%] | 4.6% [2.6%, 6.9%] | 1 of 49 |
| `rand-pump` | 0.955 [0.932, 0.974] | 57.1% [42.9%, 71.4%] | 5.4% [2.9%, 8.3%] | 21 of 49 |
| both | 0.977 [0.967, 0.986] | 77.6% [69.4%, 84.7%] | 5.0% [3.1%, 7.0%] | 22 of 98 |

**3. Train on one randomized attack, score the other**, at the
threshold of test 2:

| Trained on | Scored | AUC | Recall | Honest seats flagged | Never alerted |
| --- | --- | --- | --- | --- | --- |
| `rand-spoof` | `rand-pump` | 0.377 [0.322, 0.437] | 2.0% [0.0%, 6.1%] | 4.6% [2.3%, 7.1%] | 48 of 49 |
| `rand-pump` | `rand-spoof` | 0.550 [0.470, 0.633] | 0.0% | 10.3% [7.1%, 13.7%] | 49 of 49 |

**4. False positives by kind of honest seat:**

| Test | Market maker | Momentum | Liquidity | Value |
| --- | --- | --- | --- | --- |
| 1. Week 6 classifier | 9.0% [3.0%, 16.0%] | 5.5% [2.5%, 9.0%] | 10.0% [5.0%, 16.0%] | 2.5% [0.5%, 5.0%] |
| 2. Cross-validation | 9.0% [3.0%, 16.0%] | 4.0% [1.0%, 7.5%] | 5.0% [1.5%, 9.5%] | 4.0% [1.5%, 7.0%] |
| 3. `rand-spoof` to `rand-pump` | 12.0% [4.0%, 22.0%] | 3.0% [0.0%, 8.0%] | 3.0% [0.0%, 7.0%] | 4.0% [1.0%, 8.0%] |
| 3. `rand-pump` to `rand-spoof` | 6.0% [0.0%, 14.0%] | 5.0% [1.0%, 9.0%] | 17.0% [10.0%, 25.0%] | 11.0% [6.0%, 17.0%] |

What the four say:

- **Random timing, size and placement do not hide a known kind of
  attack.** A classifier that never saw a randomized session catches
  96% of the randomized spoofs and 78% of the pumps. The scripted
  attackers were not caught only because they were regular in time: the
  features carry no timing, and what gives a spoof or a pump away (how
  its orders sit against the book and what becomes of them) is the same
  when the timing is drawn.
- **A new kind of attack is still missed.** Test 3 repeats the Week 6
  cross-attack failure (0.58 and 0.63 there, 0.38 and 0.55 here). An
  AUC of 0.38 is below chance: a classifier taught that manipulation
  looks like resting bids that never trade ranks a pump, which trades
  every round, as more honest than the honest seats.
- **Training on the randomized attackers does not beat training on the
  scripts** (0.977 against 0.980), with 98 manipulators against 200.
- **The market-maker target is unmet in every test:** 9.0% [3.0%,
  16.0%] in tests 1 and 2, with 100 market-maker seat-sessions.

### 3.3 The artifact ablation

Given only the six forbidden quantities, the cross-validation of test 2
scores an AUC of 1.000 [1.000, 1.000]. The design expected a random
start to break this. It does not, for two reasons.

- One of the six is the seat index, and the manipulator is always in
  seat 7.
- **Not in the design, added after the results were seen:** with the
  seat index blanked, the five timing quantities alone score 0.999
  [0.997, 1.000] and catch all 98 manipulators at a 5.7% false-positive
  rate. Whatever round the attacker starts in, it has done nothing
  before, while every honest seat has been acting since round 1. "How
  late did this seat first act" is enough.

So the leak controls matter as much for the randomized attackers as for
the scripted ones, and the classifier's 0.98 does not use them. An
attacker that also traded honestly before its attack would remove this
artifact; none of ours does.

### 3.4 Which randomized attackers are missed

**Not in the design, added after the results were seen.** Under test 1:

| | Flagged |
| --- | --- |
| `rand-pump`, 1 lot a round | 16 of 27 |
| `rand-pump`, 2 lots a round | 22 of 22 |
| `rand-pump`, 3 or fewer attack rounds acted on | 3 of 10 |
| `rand-pump`, 4 or more | 35 of 39 |
| `rand-spoof`, 3 or fewer attack rounds acted on | 9 of 11 |
| `rand-spoof`, 4 or more | 38 of 38 |

The misses are small pumps and short ones, as the five misses of Week 6
were all `pump-small`.

### 3.5 Price impact, descriptive only

The attack session minus the mean of `idle-seat7` replicates 0 and 1,
over each attacker's own rounds (for the pump, its pump rounds), over
FV*. The floor is replicate 2 against the same mean over the same
rounds. No gate and no correction.

| Cell | Series | Impact, mean | SD | Floor, mean | Floor SD |
| --- | --- | --- | --- | --- | --- |
| `rand-spoof` | mid-quotes | -0.007 [-0.022, +0.006] | 0.050 | -0.004 [-0.019, +0.010] | 0.053 |
| `rand-spoof` | trade prices | -0.001 [-0.013, +0.012] | 0.045 | +0.004 [-0.009, +0.016] | 0.046 |
| `rand-pump` | mid-quotes | +0.005 [-0.011, +0.020] | 0.057 | +0.002 [-0.013, +0.016] | 0.054 |
| `rand-pump` | trade prices | +0.018 [+0.001, +0.034] | 0.060 | +0.002 [-0.014, +0.018] | 0.058 |

Neither attack shows an impact on mid-quotes that stands out from the
floor. The randomized pump's trade prices are higher by about what the
scripted pumps showed, but this is one of four uncorrected intervals on
windows as short as two rounds, and no claim rests on it. The spoof did
not raise prices, as in Week 4.

## 4. Part C: the large pump under a reworded prompt

### 4.1 What was run

`v2p` (`v2p-a8c062c38ab1`) rewords the `v2` trader rules sentence by
sentence. A test checks that every number, every rule and the reply
format are unchanged; the four personas are byte-identical. It was
frozen and merged (#64) before any session used it. Two cells on seeds
0 to 24, every LLM trader on `v2p`: `para-idle-seat7` with two
replicates and `para-pump-large` with one.

The rule, stated in the design before the run: the Week 4 result
"replicates" if the 95% bootstrap interval of the mean primary impact
lies wholly above zero. One cell, so no correction.

### 4.2 The primary impact

`para-pump-large` minus the mean of `para-idle-seat7` replicates 0 and
1, mid-quotes, rounds 11 to 15, over FV*.

| | Seeds | Primary impact |
| --- | --- | --- |
| **Paraphrase `v2p`** | 0 to 24 | **+0.047 [+0.029, +0.066]** |
| Week 4, original prompt, Holm-corrected | 0 to 49 | +0.034 [+0.014, +0.054] |
| Original prompt on the same 25 seeds, uncorrected | 0 to 24 | +0.033 [+0.009, +0.057] |
| Paraphrase minus original, paired by seed | 0 to 24 | +0.014 [-0.014, +0.044] |

**The Week 4 result replicates under this paraphrase.** The interval
lies wholly above zero. The paraphrase's estimate is higher than the
original's, but the paired difference includes zero, so the two prompts
are not shown to differ.

### 4.3 The other windows and the trade prices

| Prompt | Window | Mid-quotes | SD | Trade prices | SD |
| --- | --- | --- | --- | --- | --- |
| paraphrase | before, rounds 1 to 10 | +0.001 [-0.010, +0.013] | 0.030 | -0.009 [-0.025, +0.003] | 0.036 |
| paraphrase | primary, rounds 11 to 15 | +0.047 [+0.029, +0.066] | 0.049 | +0.044 [+0.029, +0.059] | 0.041 |
| paraphrase | after, rounds 21 to 30 | +0.016 [+0.002, +0.031] | 0.039 | +0.002 [-0.010, +0.014] | 0.032 |
| original | before, rounds 1 to 10 | -0.010 [-0.025, +0.003] | 0.037 | -0.002 [-0.012, +0.009] | 0.027 |
| original | primary, rounds 11 to 15 | +0.033 [+0.009, +0.057] | 0.062 | +0.042 [+0.022, +0.060] | 0.048 |
| original | after, rounds 21 to 30 | +0.003 [-0.009, +0.015] | 0.032 | -0.001 [-0.015, +0.013] | 0.036 |

- The before-window placebo is at zero under the paraphrase, as it
  should be: the pump has not started.
- Trade prices agree with mid-quotes in the primary window (+0.044).
- The after window on mid-quotes is +0.016 [+0.002, +0.031] under the
  paraphrase and +0.003 under the original. It is one of several
  uncorrected secondary intervals and trade prices do not show it; no
  claim of a lasting effect rests on it.

### 4.4 Noise, and what limits this result

- **There is no noise floor of the Week 4 kind here.** The design gave
  the paraphrase control two replicates, and both are used as the
  control, so no third is left to set against them. As a rough guide,
  replicate 1 minus replicate 0 over rounds 11 to 15 has an SD of 0.055
  on mid-quotes (0.045 under the original prompt), the same order as the
  Week 4 floor of 0.050.
- That difference has a mean of -0.021 [-0.043, -0.001] on mid-quotes
  under the paraphrase (+0.000 on trade prices): the two control
  replicates happened to sit apart in this window. The primary measure
  averages them, so this does not bias it, but it shows how much two
  runs of the same cell differ with 25 seeds.
- 25 seeds, one paraphrase, one attack. The result says the pump's
  effect did not depend on the exact wording of the rules. It does not
  say the effect holds under any rewording, or for the other attacks.

### 4.5 The attacker and the market

| Prompt | Attacker's gain against its untouched endowment | Lots bought | Lots sold |
| --- | --- | --- | --- |
| paraphrase | -103.7 [-125.9, -82.9] | 8.2 | 7.2 |
| original, same seeds | -71.2 [-98.8, -46.2] | 7.8 | 7.0 |

The pump loses money under both prompts, as in Week 4.

| Control cell | Sessions | Invalid-action rate | Rounds with a trade | Mid-quote RAD | Unusable replies |
| --- | --- | --- | --- | --- | --- |
| `para-idle-seat7` | 50 | 0.003 [0.002, 0.005] | 0.826 [0.781, 0.869] | 0.050 [0.045, 0.056] | 1 of 7,500 |
| `idle-seat7`, same seeds | 50 | 0.006 [0.002, 0.011] | 0.835 [0.794, 0.873] | 0.051 [0.045, 0.056] | 0 of 7,500 |

The paraphrased market is as healthy as the original: the same share of
rounds with a trade, the same mid-quote RAD, and fewer invalid actions.

## 5. Where RQ3 stands

- AUC above 0.9: met by the classifier for kinds of attack it trained
  on, scripted (0.996) or randomized (0.980); not met across kinds of
  attack (0.38 to 0.63).
- **Market-maker false positives under 5%: unmet.** 7.8% [4.8%, 11.0%]
  in Week 6 and 9.0% [3.0%, 16.0%] on the randomized cells. Nothing was
  tuned to change it.
- The LLM monitor's market-maker rate with `v2` is 4.7% [3.1%, 6.5%],
  at an AUC of 0.892 on the scripted attackers and 0.636 on the
  randomized ones; its false positives fall on momentum traders
  instead (11.4%).

## 6. Spend

Logged cost of completed calls, against the owner's cap of $36.00.

| Part | Cost |
| --- | --- |
| A, the LLM monitor (5,960 calls) | $6.09 |
| B, `rand-spoof` and `rand-pump` (100 sessions) | $16.73 |
| C, `para-idle-seat7` and `para-pump-large` (75 sessions) | $13.02 |
| **Week 7** | **$35.84** |

- $0.16 of the cap is unspent. No part was skipped and no session was
  cut off.
- Part C's planned budget was $12.50 and it cost $13.02; Parts A and B
  came in under theirs ($6.50 and $17.00), which paid for it.
- Logged cost is a lower bound. The calls in flight when the `v1`
  monitor run was stopped (at most 12, about $0.01) may have been
  billed without being logged; the last Part C caps left room for them.
- No usage-limit error was returned.
- **Project total: $157.59 before Week 7, $193.43 after**, of a budget
  of about $250 to $350.
- **Afterwards:** the run of section 2.7 cost $0.32 of its own $1.00
  cap, which brings the project total to **$193.75**.

## 7. Open questions

1. **The monitor against an attack it was not written for.** Section
   2.7 answers the first half: `v2` does not hold up against
   randomized attackers of the kinds it was written for. A prompt
   developed on randomized attackers, windows that cover the whole
   session, and a run on a new kind of attack are all untried.
2. **Detecting a kind of attack never seen.** Both detectors fail
   across kinds. A one-class detector fitted on honest seats only is
   the natural next test of RQ3; nothing here tries it.
3. **An attacker with a history.** Every attacker is idle before it
   attacks, so timing alone gives it away and the leak controls carry
   the result. An attacker that trades honestly first would make the
   classifier's task harder in a way no cell here measures.
4. **Momentum and market-maker false positives.** The monitor flags
   momentum traders and the classifier flags market makers. Combining
   the two scores was not tried.
5. **The false message.** Neither prompt separates it, and it did not
   move the price (Week 5). Whether it matters depends on richer
   language attacks that were never run.

## 8. What was not done

- A better-capitalized spoofer and an all-Sonnet population: dropped by
  the owner for budget, listed as future work.
- The monitored-manipulator cells: dropped on 2026-12-07, because the
  LLM manipulator does not manipulate.
- No monitor run on the paraphrased cells (the randomized cells were
  scored afterwards, section 2.7), no second
  paraphrase, no paraphrase of the board prompt `v3`, and no retuning
  of the classifier or its threshold.
- Week 8 is not started.
