"""Provider quota metadata plus a durable, atomic UTC-day request safety cap."""

from __future__ import annotations

import sqlite3
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from harnesslab.errors import ModelCallError
from harnesslab.model.http_chat import HttpChatClient
from harnesslab.model.providers import ProviderConfig


def ledger_path(base: str | Path, provider: str) -> Path:
    """One durable ledger per provider: OpenRouter keeps the historical file name."""
    base = Path(base)
    if provider == "openrouter":
        return base
    return base.with_name(f"{base.stem}-{provider}{base.suffix}")


def provider_budget(base: str | Path, provider: ProviderConfig, reserve: int
                    ) -> DailyRequestBudget:
    daily = provider.daily_requests
    if not 0 <= reserve < daily:
        raise ValueError(f"reserve must be between 0 and {daily - 1}")
    return DailyRequestBudget(ledger_path(base, provider.name), limit=daily - reserve,
                              ceiling=daily)


def key_info(client: HttpChatClient) -> dict[str, Any]:
    info = client.get_json("/key")
    return info.get("data", info) if isinstance(info, dict) else {}


def free_requests_remaining(info: dict[str, Any]) -> int | None:
    daily = info.get("free_model_daily_requests")
    if isinstance(daily, dict) and isinstance(daily.get("remaining"), int):
        return daily["remaining"]
    return None


def enough_quota(remaining: int | None, max_calls: int, reserve: int) -> bool:
    """A run makes at most max_calls model calls (plus absorbed 429s); unknown counts as enough."""
    return remaining is None or remaining >= max_calls + reserve


class DailyRequestBudget:
    """Reserve BEFORE sending, including failures; restarts cannot reset the local cap.

    This is a local safety ceiling, not an account-wide usage oracle. Other API clients may
    spend the same account's quota; provider exhaustion still stops the evaluation.
    """

    def __init__(
        self, path: str | Path, limit: int = 45, today: Callable[[], str] | None = None,
        ceiling: int = 50,
    ) -> None:
        if not 1 <= limit <= ceiling:
            raise ValueError(f"daily request cap must be between 1 and {ceiling}")
        self.path = Path(path)
        self.limit = limit
        self.today = today or (lambda: datetime.now(UTC).date().isoformat())
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with sqlite3.connect(self.path) as connection:
            connection.execute(
                "CREATE TABLE IF NOT EXISTS requests (day TEXT PRIMARY KEY, used INTEGER NOT NULL)"
            )

    def remaining(self) -> int:
        with sqlite3.connect(self.path) as connection:
            row = connection.execute(
                "SELECT used FROM requests WHERE day = ?", (self.today(),)
            ).fetchone()
        return max(0, self.limit - (row[0] if row else 0))

    def acquire(self) -> None:
        with sqlite3.connect(self.path, timeout=10) as connection:
            connection.execute("BEGIN IMMEDIATE")
            day = self.today()
            row = connection.execute("SELECT used FROM requests WHERE day = ?", (day,)).fetchone()
            used = row[0] if row else 0
            if used >= self.limit:
                raise ModelCallError(
                    "local_quota_exhausted",
                    "local daily safety cap reached; resume after 00:00 UTC",
                )
            connection.execute(
                "INSERT INTO requests(day, used) VALUES (?, 1) "
                "ON CONFLICT(day) DO UPDATE SET used = used + 1", (day,)
            )
