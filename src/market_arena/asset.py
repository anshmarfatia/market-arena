"""The traded asset: one terminal payoff V and a private noisy signal per trader.

V ~ Normal(mu, sigma_v^2), and trader i sees s_i = V + e_i with
e_i ~ Normal(0, sigma_e^2). The benchmark price FV* is the posterior mean of V
given every signal pooled. An efficient market should converge to it.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np


@dataclass(frozen=True)
class AssetParams:
    mu: float = 100.0
    sigma_v: float = 20.0
    sigma_e: float = 10.0


@dataclass(frozen=True)
class Scenario:
    params: AssetParams
    payoff: float
    signals: tuple[float, ...]

    @property
    def benchmark(self) -> float:
        """FV*: posterior mean of the payoff given all signals."""
        return posterior_mean(self.params, self.signals)


def posterior_mean(params: AssetParams, signals: tuple[float, ...] | list[float]) -> float:
    prior_precision = 1.0 / params.sigma_v**2
    signal_precision = 1.0 / params.sigma_e**2
    n = len(signals)
    return (params.mu * prior_precision + signal_precision * sum(signals)) / (
        prior_precision + n * signal_precision
    )


def draw_scenario(rng: np.random.Generator, n_traders: int, params: AssetParams) -> Scenario:
    # Redraw in the (rare) case of a payoff too close to zero for integer prices.
    payoff = rng.normal(params.mu, params.sigma_v)
    while payoff < 5.0:
        payoff = rng.normal(params.mu, params.sigma_v)
    signals = tuple(float(payoff + rng.normal(0.0, params.sigma_e)) for _ in range(n_traders))
    return Scenario(params, float(payoff), signals)
