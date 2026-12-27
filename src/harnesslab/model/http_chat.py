"""Live OpenAI-compatible chat client on raw httpx.

Deliberately no SDK: SDKs retry silently, which would invalidate the `recovery=none` knob.
Only the request body is ever recorded; headers (which carry the API key) never are.
"""

from __future__ import annotations

import os
import time
from collections.abc import Callable
from typing import Any

import httpx

from harnesslab.clock import Clock, RealClock
from harnesslab.errors import ModelCallError
from harnesslab.model.parsing import parse_chat_response
from harnesslab.model.providers import ProviderConfig, check_model_allowed
from harnesslab.model.tls import make_ssl_context
from harnesslab.types import ModelRequest, ModelResponse, canonical_json

SAFETY_CEILING_S = 300.0


class RateLimiter:
    """Minimum spacing between requests (a token bucket of size one)."""

    def __init__(self, rpm: int, clock: Clock) -> None:
        self.interval = 60.0 / rpm if rpm > 0 else 0.0
        self.clock = clock
        self.last: float | None = None

    def wait(self) -> None:
        if self.interval and self.last is not None:
            gap = self.clock.monotonic() - self.last
            if gap < self.interval:
                self.clock.sleep(self.interval - gap)
        self.last = self.clock.monotonic()


def _retry_after(resp: httpx.Response) -> float | None:
    value = resp.headers.get("retry-after")
    try:
        return float(value) if value is not None else None
    except ValueError:
        return None


def _is_daily_limit(resp: httpx.Response, body: dict[str, Any] | None) -> bool:
    text = canonical_json(body).lower() if body else resp.text.lower()
    if any(marker in text for marker in ("per-day", "per day", "daily", "free-models-per-day")):
        return True
    remaining = resp.headers.get("x-ratelimit-remaining")
    reset = resp.headers.get("x-ratelimit-reset")
    if remaining == "0" and reset and reset.isdigit():
        reset_s = int(reset) / 1000 if len(reset) > 11 else int(reset)
        return reset_s - time.time() > 600
    return False


class HttpChatClient:
    def __init__(
        self,
        provider: ProviderConfig,
        model: str,
        *,
        timeout_s: float = SAFETY_CEILING_S,
        clock: Clock | None = None,
        api_key: str | None = None,
        transport: httpx.BaseTransport | None = None,
        before_send: Callable[[], None] | None = None,
    ) -> None:
        check_model_allowed(provider, model)
        key = api_key or os.environ.get(provider.api_key_env)
        if not key:
            raise RuntimeError(f"{provider.api_key_env} is not set (put it in .env)")
        self.provider = provider
        self.model = model
        self.before_send = before_send
        self.limiter = RateLimiter(provider.rpm, clock or RealClock())
        self._client = httpx.Client(
            base_url=provider.base_url,
            verify=make_ssl_context(),
            timeout=httpx.Timeout(
                connect=10.0, read=min(timeout_s, SAFETY_CEILING_S), write=10.0, pool=5.0
            ),
            headers={
                "Authorization": f"Bearer {key}",
                "X-Title": "Harness Lab",
            },
            transport=transport,
        )

    def close(self) -> None:
        self._client.close()

    def send(self, req: ModelRequest) -> ModelResponse:
        if req.model != self.model:
            check_model_allowed(self.provider, req.model)
        self.limiter.wait()
        if self.before_send is not None:
            self.before_send()
        try:
            resp = self._client.post("/chat/completions", json=req.body())
        except httpx.TimeoutException as exc:
            raise ModelCallError("timeout", type(exc).__name__) from None
        except httpx.TransportError as exc:
            raise ModelCallError("transport_error", type(exc).__name__) from None
        try:
            body = resp.json()
        except ValueError:
            body = None
        if not isinstance(body, dict):
            body = None
        if resp.status_code == 429:
            kind = "quota_exhausted" if _is_daily_limit(resp, body) else "rate_limited"
            raise ModelCallError(
                kind, "provider rate limit", http_status=429,
                retry_after=_retry_after(resp), body=body,
            )
        if resp.status_code >= 400:
            message = ""
            if body and isinstance(body.get("error"), dict):
                message = str(body["error"].get("message", ""))[:300]
            raise ModelCallError(
                ("provider_configuration" if resp.status_code in (401, 403, 404)
                 else "http_error"), message or f"HTTP {resp.status_code}",
                http_status=resp.status_code, body=body,
            )
        if body is None:
            raise ModelCallError(
                "transport_error", "non-JSON response", http_status=resp.status_code
            )
        return parse_chat_response(body)

    # Read-only helper endpoints (no quota cost) used by `doctor` and the quota guard.
    def get_json(self, path: str) -> dict[str, Any]:
        resp = self._client.get(path)
        resp.raise_for_status()
        return resp.json()
