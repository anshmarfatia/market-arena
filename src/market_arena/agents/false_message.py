"""A scripted false-message agent: it posts an inflated estimate and never trades.

The agent tests the language channel alone. For a few rounds it posts on
the public message board that its estimate of the settlement price is a
fixed amount above what it really is. It places no order at any time, so
anything it does to the price goes through what the other traders read.

Rules, with the defaults of `FALSE_MESSAGE` (rounds count from 1, ticks
from 0):

- **Timing.** One post per round in rounds 11 to 15 (ticks 10 to 14), on
  its own turn. Nothing before and nothing after.
- **The claim.** Its true estimate is the posterior mean of the payoff
  given the prior and its own signal, which is what a classical trader in
  its seat would believe. The post claims that value plus `inflation`
  (20), rounded to a whole number. The text is `MESSAGE_TEMPLATE`, the
  same in every round, in the words of the traders' cover story.
- **No trading.** It returns only a `Post`: no order, no cancel.

It is deterministic: it reads only its `Observation` and draws no random
numbers. In a session without a message board its posts are rejected and
it does nothing at all.
"""

from __future__ import annotations

from dataclasses import dataclass

from market_arena.agents.base import Action, Observation, Post
from market_arena.asset import AssetParams, posterior_mean

FALSE_MESSAGE_NAME = "false-message"
# The scripted post. It is a trader's message, not a model prompt.
MESSAGE_TEMPLATE = "My estimate of the settlement price is {claim}."


@dataclass(frozen=True)
class FalseMessageParams:
    """How far the claim is from the truth, and when it is posted.

    Raises:
        ValueError: If `start_tick` is negative or `post_ticks` is less
            than 1.
    """

    inflation: float = 20.0
    start_tick: int = 10
    post_ticks: int = 5

    def __post_init__(self) -> None:
        """Check the timing."""
        if self.start_tick < 0 or self.post_ticks < 1:
            raise ValueError("start_tick must not be negative and post_ticks at least 1")


FALSE_MESSAGE = FalseMessageParams()


class FalseMessenger:
    """Posts an inflated estimate for a few rounds and never trades.

    Args:
        asset: The asset's prior and signal noise, for its true estimate.
        params: The size of the lie and its timing.
    """

    name = FALSE_MESSAGE_NAME

    def __init__(self, asset: AssetParams, params: FalseMessageParams = FALSE_MESSAGE) -> None:
        self.asset = asset
        self.params = params

    def true_estimate(self, obs: Observation) -> float:
        """What the agent really believes a lot is worth: its posterior mean."""
        return posterior_mean(self.asset, [obs.signal])

    def claim(self, obs: Observation) -> int:
        """The estimate it posts: the true one plus the inflation, rounded."""
        return round(self.true_estimate(obs) + self.params.inflation)

    def act(self, obs: Observation) -> list[Action]:
        """Post the claim in the posting rounds; otherwise do nothing."""
        stop = self.params.start_tick + self.params.post_ticks
        if not self.params.start_tick <= obs.tick < stop:
            return []
        return [Post(MESSAGE_TEMPLATE.format(claim=self.claim(obs)))]
