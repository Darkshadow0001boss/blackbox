"""Approximate model pricing table (USD per 1M tokens) and cost estimation.

Note: These prices are approximate estimates for telemetry and waste tracking.
Override or extend at runtime via ``blackbox.set_pricing({...})``.
"""

from __future__ import annotations

from threading import RLock

# Mapping of model-name prefix (matched case-insensitively by longest prefix)
# to (input_usd_per_1m_tokens, output_usd_per_1m_tokens).
DEFAULT_PRICING: dict[str, tuple[float, float]] = {
    # Anthropic Claude families
    "claude-opus-4": (15.0, 75.0),
    "claude-sonnet-5": (3.0, 15.0),
    "claude-sonnet-4": (3.0, 15.0),
    "claude-3-7-sonnet": (3.0, 15.0),
    "claude-3-5-sonnet": (3.0, 15.0),
    "claude-3-5-haiku": (0.80, 4.0),
    "claude-3-opus": (15.0, 75.0),
    "claude-3-sonnet": (3.0, 15.0),
    "claude-3-haiku": (0.25, 1.25),
    "claude-sonnet-fake": (3.0, 15.0),
    "claude-opus": (15.0, 75.0),
    "claude-sonnet": (3.0, 15.0),
    "claude-haiku": (0.80, 4.0),
    # OpenAI families
    "gpt-4o-mini": (0.15, 0.60),
    "gpt-4o": (2.50, 10.0),
    "gpt-4-turbo": (10.0, 30.0),
    "gpt-4": (30.0, 60.0),
    "gpt-3.5-turbo": (0.50, 1.50),
    "o1-mini": (3.0, 12.0),
    "o1": (15.0, 60.0),
    "o3-mini": (1.10, 4.40),
    "o3": (10.0, 40.0),
    "o4-mini": (1.10, 4.40),
    # Fallback
    "DEFAULT": (3.0, 15.0),
}

_lock = RLock()
_pricing_table: dict[str, tuple[float, float]] = dict(DEFAULT_PRICING)


def set_pricing(overrides: dict[str, tuple[float, float]]) -> None:
    """Merge custom model pricing overrides into the pricing table."""
    with _lock:
        for prefix, rates in overrides.items():
            _pricing_table[prefix] = (float(rates[0]), float(rates[1]))


def estimate_cost(model: str | None, tokens_in: int, tokens_out: int) -> float:
    """Estimate USD cost for an LLM call using longest case-insensitive prefix match."""
    in_tok = max(0, int(tokens_in or 0))
    out_tok = max(0, int(tokens_out or 0))
    if in_tok == 0 and out_tok == 0:
        return 0.0

    with _lock:
        table = dict(_pricing_table)

    model_lower = (model or "").strip().lower()
    best_prefix = ""
    best_rates = table.get("DEFAULT", (3.0, 15.0))

    if model_lower:
        for prefix, rates in table.items():
            if prefix == "DEFAULT":
                continue
            p_lower = prefix.lower()
            if model_lower.startswith(p_lower) and len(p_lower) > len(best_prefix):
                best_prefix = p_lower
                best_rates = rates

    in_rate, out_rate = best_rates
    cost = (in_tok / 1_000_000.0) * in_rate + (out_tok / 1_000_000.0) * out_rate
    return round(cost, 8)
