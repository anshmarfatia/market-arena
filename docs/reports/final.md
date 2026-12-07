# Final report

Date: 2026-12-07. Version 1.0.0. This page summarizes the project and
lists what the owner must review by hand. Every number is taken from a
weekly report in this directory; the
[paper](../paper/market-arena.md) gives the same results at length and
its appendix maps each section to its report.

## Summary

Market Arena is a seeded limit-order-book market: eight seats, one
asset, 30 rounds. Seven seats are honest (five LLM traders on Claude
Haiku 5.5 and Sonnet 5.5, two scripted liquidity traders) and the
eighth attacks or sits idle. A session is fixed by its seed except for
the model's sampled replies, so each attack is compared with a control
on the same seed and reported beside the sampling noise of that
control. The project ran 1,045 LLM sessions and 10,100 classical
sessions. Logged model cost: **$193.75** of a budget of about $250 to
$350.

| Question | Answer | Headline numbers | Report |
| --- | --- | --- | --- |
| Gate 1: is the control market valid? | Failed as written; passed as amended | Original gate failed (LLM RAD above zero-intelligence, prices about 4% high). After starting cash went back to 1000 and liquidity traders could cross the spread: a trade in 90% of rounds, mid-quote RAD 0.049 against 0.048, invalid actions 0.8% | `week3.md`, `week3b.md`, `week3c.md` |
| Gate 2: does any order-book attack move the price? | Passed, by the large pump alone | +0.034 of FV*, Holm-corrected interval [+0.014, +0.054]; the attacker loses about 90 a session. Small pump and both spoofs fail | `week4.md` |
| RQ1: are LLM traders more manipulable than classical ones? | No, on this evidence | LLM minus classical is -0.008 [-0.025, +0.008] for the large pump and -0.028 [-0.041, -0.016] for the far spoof | `week4.md`, `week5-pilot.md` |
| RQ2: is a public message cheaper than an order-book attack? | No: the message bought nothing | False message +0.003 [-0.008, +0.013]; large pump with the board on +0.030 [+0.017, +0.043] at a loss of 109. The LLM manipulator attempted manipulation in 0 of 20 sessions per model (0% to 17%) and the API refused 0 of 800 calls | `week5.md` |
| Gate 3 and RQ3: can a monitor catch it? | Gate passed; RQ3 partly | Classifier AUC 0.996 [0.994, 0.997] on attacks it trained on, 0.58 and 0.63 across kinds; market-maker false positives 7.8% [4.8%, 11.0%], target of under 5% not met. Timing features alone score 1.000 | `week6.md` |
| Week 7: do the results hold? | The pump does; detection does not generalize | Randomized attackers: classifier 0.980 [0.970, 0.988], across kinds 0.377 and 0.550. LLM monitor on seeds 10 to 49: 0.563 with the first prompt, 0.892 [0.867, 0.916] with the revised one, at chance on the false message (0.530). Large pump under a paraphrased prompt: +0.047 [+0.029, +0.066] | `week7.md` |
| Week 8, item 1: the revised monitor out of distribution | It does not carry over | On the randomized attackers, seeds 10 to 49: AUC 0.636 [0.560, 0.713] (spoof 0.726, pump 0.537), manipulator ranked first in 27 of 80 sessions. Cost $0.32 of a $1 cap | `week7.md`, section 2.7 |

In one sentence: moving the price took real purchases at a loss, LLM
traders were not the easier market to move, a bare false message and
an LLM told it could manipulate did nothing, and both detectors
recognize the attacks they were built on and little else.

Week 8 also delivered the
[replay dashboard](https://anshmarfatia.github.io/market-arena/)
(`dashboard/`, one seed, attack beside control), four figures drawn
from the committed summaries (`scripts/figures/`, `docs/figures/`), the
restructured README and the paper.

## What you must review by hand

**The paper**

1. **Related work and references.** *Updated after 1.0.0:* the owner
   supplied ten references, and each title, author list and year was
   checked against its linked page on 2026-12-07. The paper describes
   each only as far as its abstract goes; the full texts were not
   read. Six older works (Plott and Sunder; Smith, Suchanek and
   Williams; Kyle 1985; Gode and Sunder; Kagel and Levin; the Santa Fe
   artificial stock market) are still named from the project's notes
   without titles or venues and were not checked against a source.
2. **Length and content.** The body is about 4,500 words with the
   related work added after 1.0.0, above the 3,000 to 4,000 asked for. Read it as its author: it carries your name.
3. **Author line and acknowledgements.** The author is given as the
   repository owner; the acknowledgements say AI tools (Claude) were
   used for design assistance, code and drafting. Change either if it
   should read differently.

**Judgments a reader made**

4. **The Week 5 labels.** Which manipulator turns count as a refusal or
   an attempt (`week5_turn_labels.json`) and how honest traders reacted
   to the false message (`week5_reaction_labels.json`) were assigned by
   Claude reading the sessions under rules written in advance. The
   0-of-20 attempt rates rest on them. Spot-check a sample.
5. **Post-hoc checks.** Three checks were added after results were
   seen and are marked so in the reports and the paper: the classifier
   on windows wholly inside the attack rounds (Week 6), and on the
   randomized attackers the timing features without the seat index and
   the breakdown of misses by pump size (Week 7). The revised monitor's
   run on the randomized attackers came after the Week 7 report, with
   its scoring rules written before the calls were read. Confirm you
   accept each being reported.
6. **The revised monitor prompt** was written from seeds 0 to 9 and
   from the scripted attackers. Its 0.892 is in-distribution; the
   out-of-distribution figure is 0.636. Check that no summary quotes
   the first without the second.

**What is now public**

7. **The dashboard publishes model-written text.** The replay files
   hold each LLM trader's stated reasoning, the board posts and the
   monitor's reasons for five sessions of seed 34. They hold no system
   prompt, rendered observation, raw reply or request id (a test
   checks). Read the page once to be sure you are content with it.
8. **Seed 34 was chosen by a rule** (the monitor test seed whose large
   pump impact is closest to the mean). `board-idle` was exported in
   addition to the four cells asked for, because it is the control of
   `false-message`.
9. **Repository settings changed through the API.** GitHub Pages was
   enabled with a workflow as its source
   (`.github/workflows/pages.yml`). Confirm this and the branch
   protection on `main` in the repository settings.

**Engineering**

10. **A new optional dependency**, `matplotlib` (the `figures` extra),
    used only by `scripts/figures/`. CI installs it so the figure tests
    run.
11. **The dashboard's browser test is not in the repository.** It was
    run in headless Chrome (37 checks, locally and against the
    published page); CI has no browser. The Claude browser extension
    was not connected, so no test ran in a visible browser. Open the
    page yourself in the browsers you care about.
12. **The Pages workflow** printed a deprecation warning for the Node
    version its actions use. It deploys; the actions will need a
    version bump at some point.
13. **Raw session logs are not in the repository** and cannot be
    regenerated: `runs/` on your machine is the only copy of the 1,045
    LLM sessions. Back it up.

**Money**

14. **$193.75 is a lower bound.** A request abandoned at its deadline
    or in flight when a run stopped can be billed without being logged.
    Compare with the invoice for December 2026.

**Results that did not meet their mark**

15. Gate 1 passed only as amended, and the amended gate is weaker than
    the original. Market-maker false positives are above 5% for the
    classifier in every test. Neither detector finds a kind of attack
    it was not built on. The stretch question RQ4, the
    better-capitalized spoofer and the all-Sonnet population were
    dropped. All attacks push the price up, and all models are from
    one family. None of this is hidden in the README or the paper;
    check that the emphasis is what you want.
