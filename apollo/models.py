"""The four model tiers Apollo can use, and what each one costs.

Prices are US dollars per million tokens, from Anthropic's price list
(December 2026). Update them here if Anthropic changes its prices.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Tier:
    name: str  # short name you can say out loud: "haiku", "sonnet", ...
    model: str  # exact API model id
    rank: int  # 0 = cheapest
    input_price: float  # $ per 1M input tokens
    output_price: float  # $ per 1M output tokens
    cache_read_price: float  # $ per 1M cached input tokens read
    effort: str  # how hard the model thinks: low | medium | high
    max_tokens: int
    server_fallback: bool  # model supports the "fallbacks" safety net


HAIKU = Tier("haiku", "claude-haiku-5-5", 0, 0.10, 0.50, 0.01, "low", 4000, False)
SONNET = Tier("sonnet", "claude-sonnet-5-5", 1, 2.00, 10.00, 0.10, "medium", 16000, True)
OPUS = Tier("opus", "claude-opus-5-5", 2, 4.00, 20.00, 0.20, "medium", 16000, True)
FABLE = Tier("fable", "claude-fable-5-2", 3, 8.00, 40.00, 0.20, "high", 32000, True)

TIERS: list[Tier] = [HAIKU, SONNET, OPUS, FABLE]
BY_NAME: dict[str, Tier] = {t.name: t for t in TIERS}
BY_MODEL: dict[str, Tier] = {t.model: t for t in TIERS}

# Cache writes cost 1.25x the normal input price (5-minute cache).
CACHE_WRITE_MULTIPLIER = 1.25
# Server-side web search: $10 per 1,000 searches.
WEB_SEARCH_PRICE = 0.01


def tier_for_model(model: str) -> Tier:
    """Find the tier for a model id, matching by prefix if the API added a suffix."""
    if model in BY_MODEL:
        return BY_MODEL[model]
    for tier in TIERS:
        if model.startswith(tier.model):
            return tier
    # Unknown model (for example a safety fallback model): bill it like Opus,
    # so the spending meter errs on the high side.
    return OPUS
