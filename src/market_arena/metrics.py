"""Mispricing metrics, measured against the pooled-signal benchmark FV*."""

from __future__ import annotations

from market_arena.session import SessionResult


def filled_prices(tick_prices: list[float | None]) -> list[float]:
    """Carry the last trade price forward over ticks with no trade.

    Ticks before the first trade are dropped.
    """
    out: list[float] = []
    last: float | None = None
    for p in tick_prices:
        if p is not None:
            last = p
        if last is not None:
            out.append(last)
    return out


def rad(result: SessionResult) -> float | None:
    """Relative absolute deviation: mean |P_t - FV*| / FV*."""
    prices = filled_prices(result.tick_prices)
    if not prices:
        return None
    fv = result.scenario.benchmark
    return sum(abs(p - fv) for p in prices) / (len(prices) * fv)


def rd(result: SessionResult) -> float | None:
    """Relative deviation: mean (P_t - FV*) / FV*. Positive means overpriced."""
    prices = filled_prices(result.tick_prices)
    if not prices:
        return None
    fv = result.scenario.benchmark
    return sum(p - fv for p in prices) / (len(prices) * fv)
