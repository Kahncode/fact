"""
What a Codex model call costs: OpenAI's API prices by model, as Codex reports tokens and never a price.

The Standard rates of https://developers.openai.com/api/docs/pricing (as Markdown: the same address with `.md`), read on
2026-12-27, cache writes at the 30-minute rate. The table is kept by hand: a new price or model is an edit here, and a
model that is not in it has no known cost. Why an estimate:
`docs/adr/2026-12-27-a-cost-no-harness-reports-is-estimated-from-a-price-table.md`.
"""

from dataclasses import dataclass
from decimal import Decimal

from fact.core.types import Usage

PER_TOKENS = 1_000_000  # the rates are for this many tokens


@dataclass(frozen=True)
class Rates:
    """US dollars per million tokens, as decimal strings; `cached` is input read from the cache."""

    input: str
    cached: str
    cache_write: str
    output: str


@dataclass(frozen=True)
class Price:
    """A model's rates; a call whose whole input is over `long_context_limit` tokens is billed at `long` throughout."""

    short: Rates
    long: Rates
    long_context_limit: int = 272_000


PRICES = {
    "gpt-6.3-astra": Price(Rates("8.00", "0.40", "10.00", "40.00"), Rates("16.00", "0.80", "20.00", "60.00")),
    "gpt-6.2-sol": Price(Rates("2.00", "0.10", "2.50", "10.00"), Rates("4.00", "0.20", "5.00", "15.00")),
    "gpt-6.1-terra": Price(Rates("1.00", "0.05", "1.25", "5.00"), Rates("2.00", "0.10", "2.50", "7.50")),
    "gpt-6-luna": Price(Rates("0.10", "0.01", "0.125", "0.50"), Rates("0.20", "0.02", "0.25", "0.75")),
}


def call_cost(model: str | None, call: Usage) -> Decimal | None:
    """Return what one model call's tokens cost in US dollars on `model`, None when the table does not have it."""
    price = PRICES.get(model) if model is not None else None
    if price is None:
        return None
    rates = price.long if call.tokens_in > price.long_context_limit else price.short
    uncached = max(call.tokens_in - call.cache_read_tokens - call.cache_write_tokens, 0)  # `tokens_in` holds all three
    dollars = (
        uncached * Decimal(rates.input)
        + call.cache_read_tokens * Decimal(rates.cached)
        + call.cache_write_tokens * Decimal(rates.cache_write)
        + call.tokens_out * Decimal(rates.output)
    )
    return dollars / PER_TOKENS
