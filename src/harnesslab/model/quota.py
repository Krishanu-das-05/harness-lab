"""OpenRouter free-tier quota guard (read-only key endpoint; costs no quota)."""

from __future__ import annotations

from typing import Any

from harnesslab.model.http_chat import HttpChatClient


def key_info(client: HttpChatClient) -> dict[str, Any]:
    info = client.get_json("/key")
    return info.get("data", info) if isinstance(info, dict) else {}


def free_requests_remaining(info: dict[str, Any]) -> int | None:
    daily = info.get("free_model_daily_requests")
    if isinstance(daily, dict) and isinstance(daily.get("remaining"), int):
        return daily["remaining"]
    return None


def enough_quota(remaining: int | None, max_steps: int, reserve: int) -> bool:
    """A run makes at most max_steps model calls (plus absorbed 429s); unknown counts as enough."""
    return remaining is None or remaining >= max_steps + reserve
