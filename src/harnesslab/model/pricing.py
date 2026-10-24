"""Notional cost: what a run would cost at a pinned reference price. Actual spend is $0."""

from __future__ import annotations

import tomllib
from functools import cache
from pathlib import Path

PRICING_FILE = Path(__file__).resolve().parents[3] / "pricing.toml"


@cache
def reference_prices() -> tuple[float, float]:
    """(USD per 1M input tokens, USD per 1M output tokens)."""
    if not PRICING_FILE.exists():
        return (0.0, 0.0)
    data = tomllib.loads(PRICING_FILE.read_text(encoding="utf-8"))
    ref = data["reference"]
    return float(ref["input_per_mtok_usd"]), float(ref["output_per_mtok_usd"])


def notional_cost(prompt_tokens: int, completion_tokens: int) -> float:
    inp, out = reference_prices()
    return round(prompt_tokens / 1e6 * inp + completion_tokens / 1e6 * out, 6)
