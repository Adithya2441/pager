"""USD per 1M tokens (standard tier, short context), from the OpenAI pricing page on 2026-11-27.
Local (Ollama) calls cost $0 per token; hardware/electricity is covered in the report's cost section."""

from __future__ import annotations

PRICES = {
    "gpt-6-luna": (0.10, 0.50),
    "gpt-6.1-terra": (1.00, 5.00),
    "gpt-6-sol": (2.00, 10.00),
    "gpt-5.4-mini": (0.75, 4.50),
    "gpt-5.4-nano": (0.20, 1.25),
}
PRICES_DATE = "2026-11-27"
FREE_PROVIDERS = {"ollama"}


def cost_usd(by_model: list[dict] | None) -> float | None:
    """Cost of one incident from per-(provider, model) token totals. None if any model is unpriced."""
    if not by_model:
        return None
    total = 0.0
    for row in by_model:
        if row["provider"] in FREE_PROVIDERS:
            continue
        if row["model"] not in PRICES:
            return None
        pin, pout = PRICES[row["model"]]
        total += row["input_tokens"] / 1e6 * pin + row["output_tokens"] / 1e6 * pout
    return round(total, 6)
