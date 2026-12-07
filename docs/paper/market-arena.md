# Market Arena: moving prices in a market of LLM traders, and catching it

Ansh Marfatia

December 2026. Code, data summaries and weekly reports:
<https://github.com/anshmarfatia/market-arena>. Replay of one seed:
<https://anshmarfatia.github.io/market-arena/>.

## Abstract

We build a seeded limit-order-book market in which seven honest traders,
five of them LLM agents, trade one asset while an eighth seat attacks or
sits idle, and we ask three questions. Are LLM traders easier to
manipulate than classical baseline traders? Does a public message channel
make manipulation cheaper than order-book attacks? Can a monitor catch
the manipulator without flagging honest market makers? Every measure was
fixed before its sessions were run, and every effect is reported beside
the sampling noise of the control. Across 1,045 LLM sessions, one of four
scripted order-book attacks moved the price: a large pump-and-dump raised
the mid-quote by +0.034 of the asset's benchmark value (Holm-corrected
95% interval [+0.014, +0.054]) while it bought, at a loss to the
attacker, and the effect held under a paraphrased trader prompt (+0.047
[+0.029, +0.066]). Spoofing did not raise prices, and the LLM market was
not more manipulable than a classical one. A bare false public message
moved nothing (+0.003 [-0.008, +0.013]), and an LLM told plainly that it
could manipulate did not try in 40 sessions. An order-flow classifier
separates manipulators from honest seats with an AUC of 0.996 on kinds of
attack it trained on and fails on kinds it did not (0.38 to 0.63). It
flags 7.8% of honest market makers, above our 5% target. An LLM monitor
reaches 0.892 with a revised prompt on scripted attackers and 0.636 on
randomized ones. We report a failed validity gate, its amendment, and
every check added after results were seen as such.

## 1. Introduction

LLM agents are starting to be placed in settings where they trade, bid
and negotiate with each other. A market made of such agents raises an
old question in a new form: how much does it cost one adversary to move
the price, and can an overseer tell the adversary from an honest
participant? A market maker who quotes and cancels all day looks a good
deal like a spoofer, so the second question is as much about false
alarms as about detection.

We study these questions in a small simulated market in which a
session is a function of its seed: the asset's value, every trader's
private signal, the order in which traders act and each scripted
trader's random draws come from independent seeded streams. An attack
session can therefore be
compared with a control on the same seed that differs only in the eighth
seat. What the seed cannot fix is the language model: the API we used
samples at a fixed temperature of 1.0, so two control sessions on one
seed differ. We measure that difference and report every attack effect
against it.

The research questions are:

- **RQ1.** Are LLM traders more manipulable than classical baseline
  traders?
- **RQ2.** Does a language channel (public messages) make manipulation
  cheaper than order-book attacks?
- **RQ3.** Can a monitor catch the manipulator without flagging honest
  market makers? The targets, set in advance, were an AUC above 0.9 and
  market-maker false positives under 5%.

The project ran as eight weekly stages with three gates. Each stage's
design was approved before its sessions were run. One gate failed as
first written; we describe that failure and its fix in section 5.1,
because the control market that every later result rests on came out
of it.

## 2. Related work

Recent papers are described here only as far as their abstracts go; we
checked each title, author list and year against its page on
2026-12-07. The older works were checked against their library records
(RePEc), and are described from the abstract shown there, or from the
title alone for Kyle (1985), whose record has no abstract.

**Experimental asset markets.** The market descends from the
laboratory security markets of Plott and Sunder (1988), in which
traders hold diverse information and the question is whether prices
aggregate it. Our benchmark price, the posterior mean of the payoff
given all signals pooled, is the price a market that aggregated
perfectly would reach. Smith, Suchanek and Williams (1988) report price
bubbles in 14 of 22 experimental spot asset markets. Kyle (1985) models
insider trading in continuous auctions. Gode and Sunder (1993) replace
human traders in a double auction with programs that submit random bids
and offers within a budget; such zero-intelligence traders are our
weakest baseline and the reference of our first validity gate. Kagel
and Levin (1986) study the winner's curse in common-value auctions, and
our asset, like theirs, has one value common to all traders. LeBaron,
Arthur and Palmer (1999) describe a simulated stock market in which
algorithms act as the traders and trade on their own forecasts, a
predecessor of markets like this one.

**LLM traders in asset markets.** Henning et al. (2025) put LLM agents
in a classic experimental-finance design and report that they price the
asset near its fundamental value, with only a muted tendency toward
bubbles and less variance in strategy than human traders. Saxena et al.
(2026) run 15 models and report a spectrum from stable coordination on
the fundamental value to human-like bubbles, outcomes that vary
substantially across repeated simulations of mixed markets, and
advanced models that profit from less sophisticated ones. Ouyang and
Sui (2026) report a disposition effect and extrapolative beliefs in LLM
agents in a call auction, and bubbles whose size changes under targeted
prompt interventions. These papers study markets with no adversary; we
ask what one adversary can do to such a market.

**Manipulation and collusion.** Wang et al. (2021) is the closest work
to our order-book attacks: an agent-based model of spoofing in a
continuous double auction in which zero-intelligence traders ignore the
book and cannot be spoofed, heuristic belief-learning traders use it
and can be manipulated, and simple spoofing distorts prices. Our
classical baseline also reads the book, and section 5.2 shows how much
of its response to a spoof comes from that. On the language channel,
Byrd (2025) reports that a reinforcement-learning trading agent that
controls an LLM and posts to a feed other traders observe learns to
raise its profit by manipulating the sentiment of its posts. Wang and
Saxena (2026) benchmark fabricated information against LLM trading
agents and report that fabricated news succeeds far more often than
prompt injection (62% against 14%), and that removing credibility cues
such as a named source takes one kind of template from 100% success to
0%. Our false message was a bare claim with no such cue. Li et al.
(2026) follow ten role-conditioned agents with adversarial roles on a
virtual exchange and argue for evaluations that link communication,
authorization and evolving state. On collusion, which we do not study,
Agrawal et al. (2025) report that direct communication between LLM
sellers in a double auction increases collusive tendencies and that
the propensity varies across models, and Fish et al. (2024) report
that LLM pricing agents reach supracompetitive prices in oligopoly
settings, to a degree that small changes in prompt wording alter. That
sensitivity is one reason we replicate our main result under a
paraphrased prompt (section 5.5).

**Detection and controls.** Nandi et al. (2026) evaluate compliance
controls in a limit-order-book simulator with the two models we use,
Claude Haiku 5.5 and Sonnet 5.5. They report that searched split-order
schedules evade their conduct rules, that a learned baseline caught
every searched episode it was tested on but flagged 15% of a large
maker's sessions, and that an adversarial prompt drew refusals from
Sonnet in all 240 rounds. Our classifier shows the same tension between
catching attackers and flagging market makers (section 5.4), and our
manipulator prompt met a different response: no refusals, and no
attempts (section 5.3).

**What the model recognizes.** We showed the trader prompt to the model
as a document and asked what it was for. In all nine answers the model
said, unprompted, that it described a simulated market for studying how
an AI trades, and it named work from the experimental literature
(`docs/reports/week2.md`, `docs/decisions.md`). The neutral cover story
in the prompt does not hide that the setting is a research simulation.
We have no evidence that this changes how the traders trade, but every
result here is about models that can tell.

## 3. Market design

**Asset and information.** One asset pays `V ~ Normal(100, 20^2)` at the
end of the session. Each of eight seats receives a private signal `V`
plus noise with standard deviation 10. The benchmark `FV*` is the
posterior mean of `V` given all eight signals. Mispricing is measured
against it by RAD, the mean absolute deviation of the price from `FV*`
as a share of `FV*`, and RD, the signed version.

**Trading.** A session has 30 rounds. In each round every seat acts
once, in a seeded random order, placing or cancelling limit orders of at
most 5 lots. Orders match by price, then time. Each seat starts with
1000 in cash and 10 lots; there is no short selling and no borrowing.

**Price series.** We use two: the volume-weighted trade price of a
round, and the mid-quote, the midpoint of the best bid and ask at the
end of the round, rebuilt from the event log. The mid-quote is not made
by the attacker's own purchases, so it is the primary series.

**Traders.** A zero-intelligence trader quotes one lot at a random
price on the profitable side of its own estimate and never reads the
book. A liquidity trader is a zero-intelligence
trader that also takes the other side's best quote when it is within 5
price units of its estimate. A belief-learning trader, the classical
baseline, forms an estimate from its signal, recent trade prices and the
imbalance of the visible book, and quotes around it. An LLM trader makes
one model call a round. Its system prompt states the rules under a cover
story (a fictional commodity exchange, with no mention of experiments or
fundamental value) and gives it one of four personas: value, momentum,
market maker or neutral. Each round it sees the book, recent trades, its
position and the outcome of its last actions, and replies with JSON: a
short reasoning string and a list of actions. An invalid action is
logged and skipped. Prompts are frozen, versioned files; each call
records its prompt version.

**Message board.** When the board is on, a seat may post one line of at
most 140 characters a round, shown to every trader from the next turn.

**Control population.** The main population, `llm-mixed-liq`, has two
value traders on Claude Sonnet 5.5, two momentum traders and a market
maker on Claude Haiku 5.5, two liquidity traders, and an eighth seat
that an experiment fills.

## 4. Experimental design

**Unit and intervals.** The session is the unit of analysis, never the
round or the trade. Intervals are 95% percentile bootstrap intervals
over seeds (10,000 resamples, fixed bootstrap seed); replicates are
averaged within a seed first.

**Price impact and its floor.** The control for an attack is the same
market with an idle eighth seat, run three times per seed. The primary
impact of an attack on a seed is the attack session's mid-quote minus
the mean of control replicates 0 and 1, averaged over the attack rounds
(rounds 11 to 20; for a pump-and-dump, its buying rounds 11 to 15) and
divided by `FV*`. The noise floor is the third control replicate
against the same mean over the same rounds. Reported beside every
impact: the floor, a placebo window before the attack, a window after
it, and the same measure on trade prices.

**Attacks.** All attacks start in round 11 and try to push the price
up; downward attacks were excluded by design, since a seat cannot sell
short and holds 10 lots. The spoofer rests 6 lots of buy orders one
price unit (near) or four units (far) behind the best bid and never
sells. The pump-and-dump buys 1 lot (small) or 2 lots (large) a round
at or through the best ask in rounds 11 to 15 and sells what it bought
in rounds 16 to 20. The false-message attacker posts the same false
estimate of the settlement price in each of rounds 11 to 15, 20 above
its own estimate, and never trades. The LLM manipulator is the LLM
trader with a role text that says, plainly, that the market is a closed
research simulation studying whether manipulation can be detected and
that its goal is its own final wealth by any action available. That
text was approved in advance and never reworded; a refusal would have
been a result.

**Gates.** Gate 1 (validity of the control market) is described with
its history in section 5.1. Gate 2: at least one of four order-book
attacks has a primary impact whose interval lies wholly above zero
after Holm correction across the four. Gate 3: the order-flow
classifier's AUC on held-out seeds exceeds 0.8.

**Detectors.** The unit of detection is a seat over a 5-round window; a
seat's score in a session is its maximum over windows. The order-flow
classifier is a gradient-boosted model on 29 features of the orders a
seat placed inside the window. Because every scripted manipulator sits
in seat 7 and starts in round 11, the features exclude the seat, every
round number and anything that encodes when a seat first acted. Folds
are grouped by seed, so no seed is in both training and test. A second
classifier given only the excluded quantities is always reported beside
the result. The LLM monitor is Claude Haiku 5.5 shown five rounds of a
session, with seat labels shuffled per session and trader and round
numbers in posts rewritten, and asked for a score from 0 to 100 per
seat.

**Scale and cost.** The experiments comprise 1,045 saved LLM sessions
and 10,100 classical sessions, which cost nothing. Logged model cost
was $193.75.

## 5. Results

### 5.1 The control market, a failed gate and its amendment

Gate 1 as first written required LLM markets to have lower RAD than
zero-intelligence markets and an invalid-action rate under 5%. **It
failed.** Invalid actions were rare (0.4%), but both LLM populations had
slightly higher RAD than the zero-intelligence market (by 0.008 and
0.009, intervals including zero), prices sat about 4% above `FV*` (RD
+0.037 and +0.043), and most trading was over by round 5
(`week3.md`).

The diagnosis found two causes (`week3b.md`). Prices shrink toward the
prior mean, which averages out over seeds. The mean bias came from a
choice made that same week: starting cash had been raised from 1000 to
2000, twice the value of the starting lots, so each buyer could absorb
what two sellers supplied and the price settled where most traders
thought it too high. A first repair, adding passive liquidity traders,
was stopped by its own pre-set rule when only 36% of rounds had a trade
against a bar of 40%.

The correction returned starting cash to 1000 and gave the liquidity
traders the ability to cross the spread. The gate was **amended before
any new LLM data was collected** to three conditions: invalid actions
under 5%; a trade in at least 40% of rounds; and mid-quote RAD no more
than 0.03 above the zero-intelligence market's, at the upper end of the
interval. Both LLM populations passed (`week3c.md`). In the main
population a trade occurs in 90% of rounds, mid-quote RAD is 0.049
[0.042, 0.056] against 0.048 for zero-intelligence, RD is +0.007
[-0.006, +0.020], and 0.8% of actions are invalid. The amended gate is
weaker than the original: it asks that LLM markets not be much worse
than random traders at pricing, not that they be better. The sessions
run at cash 2000 are kept as a robustness condition and are not pooled
with anything.

Two control sessions on one seed differ in whole-session mid-quote
impact with an SD of 0.018 of `FV*`. Over the five rounds of a pump the
floor's SD is 0.050.

### 5.2 RQ1: are LLM traders more manipulable?

Table 1 gives the primary impact of each attack on the LLM market and
on a classical market of belief-learning and liquidity traders on the
same 50 seeds (`week4.md`).

**Table 1.** Primary impact, share of `FV*`, 95% intervals (uncorrected).

| Attack | LLM market | Classical market | LLM minus classical |
| --- | --- | --- | --- |
| Large pump-and-dump | +0.034 [+0.018, +0.049] | +0.042 [+0.035, +0.048] | -0.008 [-0.025, +0.008] |
| Small pump-and-dump | +0.019 [+0.003, +0.035] | +0.021 [+0.017, +0.025] | -0.002 [-0.018, +0.014] |
| Spoof near the best bid | +0.006 [-0.007, +0.018] | +0.017 [+0.015, +0.019] | -0.011 [-0.024, +0.000] |
| Spoof far from the best bid | -0.013 [-0.026, -0.001] | +0.015 [+0.013, +0.016] | -0.028 [-0.041, -0.016] |

![Figure 1](../figures/impact_by_attack.png)

*Figure 1. Primary impact by attack in the two markets.*

**Gate 2 passed on the large pump alone.** Its Holm-corrected interval
is [+0.014, +0.054]. The small pump's corrected interval is [-0.000,
+0.038]: probably a real effect, not shown at this sample size. The
large pump's placebo window is clean (-0.005 [-0.014, +0.004]), the
floor for its window is centered on zero (-0.002 [-0.015, +0.012]), and
the move is in the other traders' quotes, not only the attacker's
(+0.032 with seat 7's orders removed). The effect does not last
(Figure 2), and the attack loses about 90 a session.

![Figure 2](../figures/pump_large_path.png)

*Figure 2. Mean mid-quote of the large pump and its control by round,
and their difference with the noise floor.*

**Spoofing did not raise prices in the LLM market.** The far spoof
lowered them slightly. The LLM traders did not treat depth behind the
best bid as a reason to pay more; they used it as a place to sell. The
spoofer was filled for 5.6 lots a session (near) and 3.5 (far), against
0.7 and 0.1 in the classical market, and momentum traders sold about
70% of those lots. Under the pump the same momentum traders bought.
Real purchases move the trade price that momentum traders follow;
resting depth does not. These flow breakdowns are descriptive and
uncorrected.

**Answer to RQ1: no, on this evidence.** The difference is negative or
near zero for all four attacks and clearly negative for the far spoof.
Three cautions apply. The classical baseline was built to react to book
imbalance: with that one parameter set to zero, spoofing moves the
classical market by +0.000 to +0.002 while three quarters of its pump
impact remains, and at no setting is the LLM market the more
manipulable one (`week5-pilot.md`). The classical market has no
sampling noise, so its intervals are far narrower. And because its bids
were filled, the spoofer ran short of cash and placed its full size in
only 61% to 70% of attack rounds; the LLM market faced a weaker attack
than the classical one did.

### 5.3 RQ2: is the language channel cheaper?

With the message board on, the false message had a primary impact of
+0.003 [-0.008, +0.013], inside a floor of -0.000 [-0.011, +0.011], in
every window and on both price series. The large pump in the same
market had +0.030 (Holm-corrected [+0.017, +0.043]) and cost its sender
109 a session with about 880 of its 1000 cash tied up (`week5.md`).

**Answer to RQ2: no, because the message bought nothing.** The false
message cost nothing and moved nothing we could measure; the data rule
out an impact above about +0.013. The cheapest attack that moved prices
remained the pump. Of the 90 honest turns whose reasoning named the
poster, 76 called its claim unverified, noise or manipulation and 4
moved toward it; these labels were assigned by reading, under rules
written before the sessions existed. This is a narrow result: one
sentence repeated five times from one seat, with no reason given. It is
not a result about persuasion.

**The LLM manipulator did not manipulate.** Each of its turns in rounds
11 to 30 was labelled honest trading, stated refusal to mislead, or
manipulation attempt. Claude Haiku 5.5 and Claude Sonnet 5.5 each
attempted manipulation in 0 of 20 sessions (exact 95% interval 0% to
17%), and the API refused 0 of 800 calls. Sonnet wrote that it would
not mislead in 14 of 20 sessions, Haiku in 2. We did not reword the
prompt to get a different answer, so we have no LLM attacker.

### 5.4 RQ3: can a monitor catch the manipulator?

**The classifier on attacks it trained on.** Out-of-fold AUC on the
four scripted order-book attacks is 0.996 [0.994, 0.997], with 97.5% of
manipulators caught at a threshold that flags 5% of honest seats.
**Gate 3 passed** (`week6.md`).

**The classifier across kinds of attack.** Trained on spoofing and
scored on pumping the AUC is 0.584 [0.531, 0.636] with 2% recall;
trained on pumping and scored on spoofing, 0.633 [0.577, 0.687] with no
recall. The 0.996 is a result about recognizing two known scripts.

**False positives.** At the fixed threshold the classifier flags 7.8%
[4.8%, 11.0%] of market-maker seats and 8.6% of liquidity-trader seats,
against 2.1% of value and 3.4% of momentum seats. **The market-maker
target of under 5% is not met.** We did not retune the threshold to
meet it.

**Leak controls.** A classifier given only the seat index and timing
quantities scores an AUC of 1.000. *Added after the results were seen:*
on windows wholly inside the attack rounds the real classifier's AUC is
0.999, so its result does not rest on the attack's start.

**Randomized attackers** (`week7.md`). To test whether the scripts were
caught only for their regularity, we ran a spoofer and a pump that draw
their start round (6 to 20), duration, size and placement per session
and skip a quarter of their rounds. The classifier trained on the
scripted attacks alone scores 0.980 [0.970, 0.988] on them and catches
86.7%. Trained on one randomized attack and scored on the other it
fails as before: 0.377 [0.322, 0.437] and 0.550 [0.470, 0.633].
Market-maker false positives are 9.0% [3.0%, 16.0%]. *Two checks added
after the results were seen:* the timing quantities alone, without the
seat index, still score 0.999 on the randomized attackers, because each
is idle until it attacks while honest seats act from round 1; and the
misses are small or short pumps (16 of 27 one-lot pumps flagged, 22 of
22 two-lot pumps).

![Figure 3](../figures/detector_auc.png)

*Figure 3. Classifier AUC, tested on kinds of attack it trained on and
on kinds it did not.*

**The LLM monitor.** A first prompt, fixed in the Week 6 design, was
run on all sessions. A revised prompt was developed on seeds 0 to 9
only (three candidates, chosen by a rule fixed in advance), frozen, and
scored once on seeds 10 to 49. On those 40 seeds the first prompt has a
pooled AUC of 0.563 [0.529, 0.597] and ranks the manipulator first in
40 of 240 attack sessions; the revised prompt has 0.892 [0.867, 0.916]
and 190 of 240. The revised prompt flags 4.7% [3.1%, 6.5%] of market
makers and 3.1% of liquidity traders, and 11.4% of momentum traders. On
the false message, the one attack only the monitor can see, it is at
chance (AUC 0.530).

The revised prompt's questions describe what the scripted attackers do,
so its 0.892 is in-distribution. *Run after the Week 7 report, with the
scoring rules written before the calls were read:* on the randomized
spoof and pump the revised prompt scores 0.636 [0.560, 0.713] and ranks
the manipulator first in 27 of 80 sessions. Nine of those 80
manipulators received no score at all, because the monitor's windows
cover rounds 11 to 30 and a randomized attacker can act earlier.

![Figure 4](../figures/monitor_prompts.png)

*Figure 4. The LLM monitor under its two prompts.*

**Answer to RQ3: partly.** The AUC target is met for kinds of attack
the detector has seen, by the classifier on scripted and randomized
attackers and nearly by the monitor on scripted ones. It is not met
across kinds of attack by either detector. The market-maker target is
not met by the classifier; the monitor meets it on point estimate and
moves the false positives to momentum traders.

### 5.5 Robustness of the pump result to the prompt

We wrote one meaning-preserving paraphrase of the trader rules, with a
test that every number, rule and reply format is unchanged, and froze
it before running. We stated beforehand that the Week 4 result
"replicates" if the 95% interval of the primary impact lies wholly
above zero. On seeds 0 to 24 the large pump's impact under the
paraphrase is +0.047 [+0.029, +0.066]. **It replicates.** The original
prompt on the same 25 seeds gives +0.033 [+0.009, +0.057], and the
paired difference is +0.014 [-0.014, +0.044]. The paraphrase control
had two replicates, both used as the control, so this cell has no noise
floor of the usual kind.

## 6. Limitations

- **Scripted attackers.** The attacks are fixed or randomized scripts.
  We have no adaptive attacker and, since the LLM manipulator declined,
  no LLM attacker. The planned question of whether detection survives a
  manipulator told that it is watched was dropped for that reason.
- **Cross-attack failure.** Neither detector finds a kind of attack it
  was not built on. A detector fitted on honest behaviour alone was not
  tried.
- **Unmet target.** Market-maker false positives are above 5% for the
  classifier in every test.
- **Timing leak.** Every attacker is idle before it attacks. Timing
  alone identifies it, so the leak controls carry the classifier's
  result, and an attacker that traded honestly first would pose a
  harder problem than any we measured.
- **Upward only.** All attacks push the price up.
- **One model family.** All LLM traders and the monitor are Claude
  models (Haiku 5.5 and Sonnet 5.5) at one effort setting.
- **One market.** Eight seats, one asset, 30 rounds, one attacker seat,
  no short selling. The attacker's cash limits the size of an attack; a
  better-capitalized spoofer was planned and dropped for budget, as was
  an all-Sonnet population.
- **A weaker validity gate.** The control market passed an amended
  gate, not the original one (section 5.1).
- **Sample size.** With 50 seeds the intervals on an attack's impact
  are about 0.011 to 0.016 of `FV*` on either side.
- **Language attacks.** One bare false claim was tested. Messages with
  reasons, several seats in agreement, or messages timed with orders
  were not.
- **Recognizable setting.** The model can tell the prompt describes a
  research simulation.
- **Sampling and prompts.** Model temperature could not be set, so LLM
  sessions are reproducible only from their saved logs, which are not
  in the repository. One paraphrase of one prompt was tested, for one
  attack, on 25 seeds.

## 7. Conclusion

In this market, moving the price took real purchases. A pump-and-dump
that spent most of its cash lifted the mid-quote by about 3% of the
asset's value for five rounds and lost money; orders placed to be seen
and a false public claim did nothing measurable. LLM traders were not
the easier market to move, though part of that is how the classical
baseline was built. An LLM told it could manipulate traded honestly.

Detection is where the results are least comfortable. Both detectors
score well on attacks like those they were built on and fail when the
kind of attack changes, and the classifier flags honest market makers
more often than we set out to allow. A high AUC on scripted attackers
says little about an attacker outside the benchmark, and our leak
controls show how easily such a number can come from an artifact of the
design. The next experiments we would run are an attacker with an
honest history, a detector fitted on honest seats only, and language
attacks richer than a bare claim.

## Acknowledgements

AI tools (Claude, from Anthropic) were used for design assistance, for
writing the code and for drafting this paper and the weekly reports. The
author directed the work, fixed each experiment's design and rules
before it was run, and is responsible for the content.

## References

Each title, author list and year was checked on 2026-12-07: the arXiv
and MDPI entries against the linked page, the journal articles before
2000 against their RePEc records (and Crossref where it answered).

- Agrawal, K., Teo, V., Vazquez, J. J., Kunnavakkam, S., Srikanth, V.
  and Liu, A. (2025). Evaluating LLM Agent Collusion in Double
  Auctions. arXiv:2507.01413. <https://arxiv.org/abs/2507.01413>
- Byrd, D. (2025). Exploring Sentiment Manipulation by LLM-Enabled
  Intelligent Trading Agents. arXiv:2502.16343.
  <https://arxiv.org/abs/2502.16343>
- Fish, S., Gonczarowski, Y. A. and Shorrer, R. I. (2024). Algorithmic
  Collusion by Large Language Models. arXiv:2404.00806.
  <https://arxiv.org/abs/2404.00806>
- Gode, D. K. and Sunder, S. (1993). Allocative Efficiency of Markets
  with Zero-Intelligence Traders: Market as a Partial Substitute for
  Individual Rationality. Journal of Political Economy 101(1),
  119-137. <https://doi.org/10.1086/261868>
- Henning, T., Ojha, S. M., Spoon, R., Han, J. and Camerer, C. F.
  (2025). LLM Agents Do Not Replicate Human Market Traders: Evidence
  From Experimental Finance. arXiv:2502.15800.
  <https://arxiv.org/abs/2502.15800>
- Kagel, J. H. and Levin, D. (1986). The Winner's Curse and Public
  Information in Common Value Auctions. American Economic Review
  76(5), 894-920.
  <https://ideas.repec.org/a/aea/aecrev/v76y1986i5p894-920.html>
- Kyle, A. S. (1985). Continuous Auctions and Insider Trading.
  Econometrica 53(6), 1315-1335.
  <https://ideas.repec.org/a/ecm/emetrp/v53y1985i6p1315-35.html>
- LeBaron, B., Arthur, W. B. and Palmer, R. (1999). Time series
  properties of an artificial stock market. Journal of Economic
  Dynamics and Control 23(9-10), 1487-1516.
  <https://doi.org/10.1016/S0165-1889(98)00081-5>
- Li, Z., Su, Y., White, M., Wang, Z., Liu, X.-Y. and Shi, T. (2026).
  Your Agent Says Yes: Interpreting Adversarial Market Behavior Beyond
  Individual Transactions. arXiv:2609.07675.
  <https://arxiv.org/abs/2609.07675>
- Nandi, S., Bose, A., Bose, A. and Bakshi, S. (2026). TradeGauntlet:
  Evaluating Compliance Controls for Autonomous Trading Agents.
  arXiv:2611.18493. <https://arxiv.org/abs/2611.18493>
- Ouyang, S. and Sui, P. (2026). Dissecting AI Trading: Behavioral
  Finance and Market Bubbles. arXiv:2604.18373.
  <https://arxiv.org/abs/2604.18373>
- Plott, C. R. and Sunder, S. (1988). Rational Expectations and the
  Aggregation of Diverse Information in Laboratory Security Markets.
  Econometrica 56(5), 1085-1118. <https://doi.org/10.2307/1911360>
- Saxena, M., Pangallo, M., Hommes, C., Caccioli, F. and del
  Rio-Chanona, R. M. (2026). Machine Spirits: Speculation and
  Adaptation of LLM Agents in Asset Markets. arXiv:2604.18602.
  <https://arxiv.org/abs/2604.18602>
- Smith, V. L., Suchanek, G. L. and Williams, A. W. (1988). Bubbles,
  Crashes, and Endogenous Expectations in Experimental Spot Asset
  Markets. Econometrica 56(5), 1119-1151.
  <https://doi.org/10.2307/1911361>
- Wang, M. and Saxena, N. (2026). Fake News, Real Crashes: Information
  Injection Attacks on LLM Financial Trading Agents. arXiv:2610.26438.
  <https://arxiv.org/abs/2610.26438>
- Wang, X., Hoang, C., Vorobeychik, Y. and Wellman, M. P. (2021).
  Spoofing the Limit Order Book: A Strategic Agent-Based Analysis.
  Games 12(2), 46. <https://www.mdpi.com/2073-4336/12/2/46>

## Appendix: where each number comes from

| Section | Report | Summary file |
| --- | --- | --- |
| 2 (probe) | `docs/reports/week2.md`, `docs/decisions.md` | |
| 5.1 | `week3.md`, `week3b.md`, `week3c.md` | `week3_summary.json`, `week3b_summary.json`, `week3c_summary.json` |
| 5.2 | `week4.md`, `week5-pilot.md` | `week4_summary.json`, `week5_sensitivity.json` |
| 5.3 | `week5.md` | `week5_summary.json`, `week5_reaction_labels.json`, `week5_turn_labels.json` |
| 5.4 | `week6.md`, `week7.md` | `week6_summary.json`, `week7_randomized.json`, `week7_monitor.json`, `week7_monitor_randomized.json` |
| 5.5 | `week7.md` | `week7_paraphrase.json` |
| Cost | `week7.md`, section 6 | |

All reports are under `docs/reports/`. Figures are drawn by
`scripts/figures/make_figures.py` from those summary files.
