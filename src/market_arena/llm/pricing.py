"""Turn token counts into dollars using a price table loaded from config.

Prices live in `prices.toml` next to this module, never in code. The table
answers two questions: what a finished call cost (`PriceTable.cost`), and the
most a call could possibly cost before it is made
(`PriceTable.worst_case_cost`), which the spend cap relies on.
"""

from __future__ import annotations

import tomllib
from collections.abc import Mapping
from dataclasses import dataclass
from importlib import resources
from pathlib import Path
from typing import Any, Literal

CacheTTL = Literal["5m", "1h"]

TOKENS_PER_MTOK = 1_000_000
_PRICE_FIELDS = ("input", "output", "cache_write_5m", "cache_write_1h", "cache_read")


@dataclass(frozen=True)
class TokenUsage:
    """Token counts for one call, in the categories the API bills separately."""

    input_tokens: int  # prompt tokens neither read from nor written to the cache
    output_tokens: int  # includes any thinking tokens
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0

    @property
    def prompt_tokens(self) -> int:
        """Total prompt length: uncached input plus cache reads and writes."""
        return self.input_tokens + self.cache_read_tokens + self.cache_write_tokens


@dataclass(frozen=True)
class PriceTier:
    """Prices in USD per million tokens for prompts up to `max_prompt_tokens`."""

    max_prompt_tokens: int | None  # None means no upper limit
    input: float
    output: float
    cache_write_5m: float
    cache_write_1h: float
    cache_read: float

    def cache_write(self, ttl: CacheTTL) -> float:
        """The cache-write price for the given cache lifetime."""
        return self.cache_write_5m if ttl == "5m" else self.cache_write_1h


@dataclass(frozen=True)
class PriceTable:
    """Prices per model, with the date and source they were taken from."""

    as_of: str
    source: str
    models: Mapping[str, tuple[PriceTier, ...]]

    def tier(self, model: str, prompt_tokens: int) -> PriceTier:
        """The tier a prompt of this length is billed on.

        Raises:
            ValueError: If the model has no entry in the table.
        """
        try:
            tiers = self.models[model]
        except KeyError:
            raise ValueError(
                f"no prices for model {model!r}; add it to prices.toml (have {sorted(self.models)})"
            ) from None
        for tier in tiers:
            if tier.max_prompt_tokens is None or prompt_tokens <= tier.max_prompt_tokens:
                return tier
        raise AssertionError("the last tier has no limit")  # guaranteed by load_price_table

    def cost(self, model: str, usage: TokenUsage, cache_ttl: CacheTTL) -> float:
        """What a call with this usage cost, in USD."""
        tier = self.tier(model, usage.prompt_tokens)
        micro_usd = (
            usage.input_tokens * tier.input
            + usage.cache_read_tokens * tier.cache_read
            + usage.cache_write_tokens * tier.cache_write(cache_ttl)
            + usage.output_tokens * tier.output
        )
        return micro_usd / TOKENS_PER_MTOK

    def worst_case_cost(
        self, model: str, max_prompt_tokens: int, max_output_tokens: int, cache_ttl: CacheTTL
    ) -> float:
        """An upper bound in USD on a call, given upper bounds on its token counts.

        Every prompt token is charged at the most expensive prompt rate (in
        practice the cache-write rate) on the tier the longest possible prompt
        would reach, and the output is assumed to use all of `max_output_tokens`.
        """
        tier = self.tier(model, max_prompt_tokens)
        prompt_rate = max(tier.input, tier.cache_read, tier.cache_write(cache_ttl))
        return (max_prompt_tokens * prompt_rate + max_output_tokens * tier.output) / TOKENS_PER_MTOK


def load_price_table(path: str | Path | None = None) -> PriceTable:
    """Load a price table from TOML; with no path, the one shipped with the package.

    Raises:
        ValueError: If the file is malformed: a missing or negative price,
            tiers out of order, a last tier with a limit, or prices that fall
            from one tier to the next (which would break `worst_case_cost`).
    """
    if path is None:
        text = resources.files("market_arena.llm").joinpath("prices.toml").read_text("utf-8")
    else:
        text = Path(path).read_text(encoding="utf-8")
    data = tomllib.loads(text)
    models = {
        name: _parse_tiers(name, entry.get("tiers", [])) for name, entry in data["models"].items()
    }
    return PriceTable(as_of=str(data["as_of"]), source=str(data["source"]), models=models)


def _parse_tiers(model: str, raw_tiers: list[dict[str, Any]]) -> tuple[PriceTier, ...]:
    if not raw_tiers:
        raise ValueError(f"{model}: at least one price tier is required")
    tiers: list[PriceTier] = []
    for raw in raw_tiers:
        missing = [f for f in _PRICE_FIELDS if f not in raw]
        if missing:
            raise ValueError(f"{model}: tier is missing {missing}")
        prices = {f: float(raw[f]) for f in _PRICE_FIELDS}
        if min(prices.values()) < 0:
            raise ValueError(f"{model}: prices must not be negative")
        tiers.append(PriceTier(max_prompt_tokens=raw.get("max_prompt_tokens"), **prices))

    if tiers[-1].max_prompt_tokens is not None:
        raise ValueError(f"{model}: the last tier must not set max_prompt_tokens")
    for lower, upper in zip(tiers, tiers[1:], strict=False):
        if lower.max_prompt_tokens is None:
            raise ValueError(f"{model}: only the last tier may omit max_prompt_tokens")
        if upper.max_prompt_tokens is not None and upper.max_prompt_tokens <= (
            lower.max_prompt_tokens
        ):
            raise ValueError(f"{model}: tiers must be in increasing order of max_prompt_tokens")
        if any(getattr(upper, f) < getattr(lower, f) for f in _PRICE_FIELDS):
            raise ValueError(f"{model}: prices must not fall from one tier to the next")
    return tuple(tiers)
