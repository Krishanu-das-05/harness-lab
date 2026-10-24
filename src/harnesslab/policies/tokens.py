"""Deterministic token estimate (chars / 3.5). Calibrated later against provider `usage`."""

from __future__ import annotations

import math
from typing import Any

from harnesslab.types import canonical_json

CHARS_PER_TOKEN = 3.5


def estimate_tokens(
    messages: list[dict[str, Any]], tools: list[dict[str, Any]] | None = None
) -> int:
    return math.ceil(len(canonical_json([messages, tools or []])) / CHARS_PER_TOKEN)
