"""The traded asset: one terminal payoff V and a private noisy signal per trader.

V ~ Normal(mu, sigma_v^2), and trader i sees s_i = V + e_i with
e_i ~ Normal(0, sigma_e^2). The benchmark price FV* is the posterior mean of V
given every signal pooled. An efficient market should converge to it.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

# Payoffs below this are redrawn: integer prices get too coarse near zero.
MIN_PAYOFF = 5.0


@dataclass(frozen=True)
class AssetParams:
    """Prior mean and spread of the payoff, and the signal noise."""

    mu: float = 100.0
    sigma_v: float = 20.0
    sigma_e: float = 10.0


@dataclass(frozen=True)
class Scenario:
    """One draw of the payoff and every trader's private signal."""

    params: AssetParams
    payoff: float
    signals: tuple[float, ...]

    @property
    def benchmark(self) -> float:
        """FV*: posterior mean of the payoff given all signals."""
        return posterior_mean(self.params, self.signals)


def posterior_mean(params: AssetParams, signals: tuple[float, ...] | list[float]) -> float:
    """Posterior mean of the payoff given `signals` (the prior mean if there are none)."""
    prior_precision = 1.0 / params.sigma_v**2
    signal_precision = 1.0 / params.sigma_e**2
    n = len(signals)
    return (params.mu * prior_precision + signal_precision * sum(signals)) / (
        prior_precision + n * signal_precision
    )


def draw_scenario(rng: np.random.Generator, n_traders: int, params: AssetParams) -> Scenario:
    """Draw a payoff of at least `MIN_PAYOFF` and one signal per trader."""
    payoff = rng.normal(params.mu, params.sigma_v)
    while payoff < MIN_PAYOFF:
        payoff = rng.normal(params.mu, params.sigma_v)
    signals = tuple(float(payoff + rng.normal(0.0, params.sigma_e)) for _ in range(n_traders))
    return Scenario(params, float(payoff), signals)
