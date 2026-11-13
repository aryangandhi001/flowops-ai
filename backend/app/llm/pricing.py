"""Usage → cost (``llm_calls.cost_usd``, ``workflow_runs.llm_cost_usd``).

Prices are USD per million tokens and change over time, so they live in one table with the date
they were checked, and unknown models cost 0 *with a flag* rather than a guess. Local models
(Ollama, llama.cpp) have no per-token price: their cost is hardware time, which the benchmark
reports separately as latency.
"""

from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

from app.llm.base import Usage

MILLION = Decimal(1_000_000)
SIX_PLACES = Decimal("0.000001")


@dataclass(frozen=True)
class Price:
    input_per_mtok: Decimal
    output_per_mtok: Decimal
    cache_read_per_mtok: Decimal


# Every entry says where and when its price was checked. Not modelled: cache *writes* (billed at
# ~1.25x input on Anthropic), so a first call with a new cached prefix is slightly under-costed.
PRICES: dict[str, Price] = {
    # Anthropic list price, from the claude-api reference table cached 2026-11-03; checked
    # 2026-11-13. USD per million tokens.
    "claude-opus-5-5": Price(Decimal("4"), Decimal("20"), Decimal("0.20")),
}

FREE_PROVIDERS = {"scripted", "none"}


def cost_usd(provider: str, model: str, usage: Usage, *,
             local: bool = False) -> tuple[Decimal, bool]:
    """Return ``(cost, known)``. ``known`` is False when no price exists for a paid model."""
    if provider in FREE_PROVIDERS or local:
        return Decimal("0"), True
    price = PRICES.get(model)
    if price is None:
        return Decimal("0"), False
    uncached = max(usage.input_tokens - usage.cache_read_tokens, 0)
    total = (Decimal(uncached) * price.input_per_mtok
             + Decimal(usage.cache_read_tokens) * price.cache_read_per_mtok
             + Decimal(usage.output_tokens) * price.output_per_mtok) / MILLION
    return total.quantize(SIX_PLACES, rounding=ROUND_HALF_UP), True
