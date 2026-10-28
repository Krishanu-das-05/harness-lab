"""In-process rate limits: a per-client sliding window and a global daily cap.

Client keys are salted hashes of the client address (the raw IP is never stored or logged).
Single-process by design: the API runs as one instance.
"""

from __future__ import annotations

import hashlib
import secrets
import threading
import time
from collections import defaultdict, deque
from datetime import UTC, datetime

_SALT = secrets.token_hex(16)


def client_key(address: str | None) -> str:
    return hashlib.sha256(f"{_SALT}|{address or '?'}".encode()).hexdigest()[:16]


class Limiter:
    def __init__(self, per_client_hourly: int, daily_cap: int) -> None:
        self.per_client = per_client_hourly
        self.daily_cap = daily_cap
        self.hits: dict[str, deque[float]] = defaultdict(deque)
        self.day = ""
        self.today = 0
        self.lock = threading.Lock()

    def check(self, key: str, now: float | None = None) -> str | None:
        """Record a hit; return a refusal reason, or None when allowed."""
        now = time.time() if now is None else now
        day = datetime.fromtimestamp(now, UTC).strftime("%Y-%m-%d")
        with self.lock:
            if day != self.day:
                self.day, self.today = day, 0
            if self.today >= self.daily_cap:
                return "daily limit reached for everyone; try again tomorrow (UTC)"
            window = self.hits[key]
            while window and now - window[0] > 3600:
                window.popleft()
            if len(window) >= self.per_client:
                return "too many requests from you this hour; try again later"
            window.append(now)
            self.today += 1
            return None

    def remaining_today(self) -> int:
        return max(0, self.daily_cap - self.today)
