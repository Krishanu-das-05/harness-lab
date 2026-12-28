"""Live OpenAI-compatible chat client on raw httpx.

Deliberately no SDK: SDKs retry silently, which would invalidate the `recovery=none` knob.
Only the request body is ever recorded; headers (which carry the API key) never are.
"""

from __future__ import annotations

import json
import os
import re
import time
from collections.abc import Callable
from typing import Any

import httpx

from harnesslab.clock import Clock, RealClock
from harnesslab.errors import ModelCallError
from harnesslab.model.parsing import parse_chat_response
from harnesslab.model.providers import ProviderConfig, check_model_allowed
from harnesslab.model.tls import make_ssl_context
from harnesslab.policies.tokens import estimate_tokens
from harnesslab.types import ModelRequest, ModelResponse, canonical_json

SAFETY_CEILING_S = 300.0
# Provider account identifiers in error text are not secrets, but they are not ours to publish.
_ACCOUNT_IDS = re.compile(r"\borg_[A-Za-z0-9]+|(?<=account ')[^']+(?=')")
_DURATION = re.compile(r"(?:(\d+(?:\.\d+)?)h)?(?:(\d+(?:\.\d+)?)m(?!s))?"
                       r"(?:(\d+(?:\.\d+)?)s)?(?:(\d+(?:\.\d+)?)ms)?$")


def redact_accounts(value: Any) -> Any:
    if isinstance(value, str):
        return _ACCOUNT_IDS.sub("[REDACTED]", value)
    if isinstance(value, dict):
        return {k: redact_accounts(v) for k, v in value.items()}
    if isinstance(value, list):
        return [redact_accounts(v) for v in value]
    return value


def parse_duration(text: str | None) -> float | None:
    """Groq reset headers: '7.66s', '2m59.56s', '450ms'."""
    match = _DURATION.match(text or "")
    if not text or not match or not any(match.groups()):
        return None
    h, m, s, ms = (float(g) if g else 0.0 for g in match.groups())
    return h * 3600 + m * 60 + s + ms / 1000


# Groq validates tool calls server-side and answers 400 when the model's output is not a
# valid reply or tool call. Other providers return such output and the executor answers it
# as a malformed/unknown tool call, for every config. Normalising restores that behaviour.
MALFORMED_GENERATION_CODES = {"tool_use_failed", "output_parse_failed"}
MALFORMED_TOOL_NAME = "invalid_tool_call"
MAX_FAILED_GENERATION_CHARS = 2000


def _failed_calls(generation: Any) -> list[dict[str, Any]]:
    if isinstance(generation, str):
        try:
            parsed = json.loads(generation)
        except json.JSONDecodeError:
            parsed = None
        if isinstance(parsed, dict | list):
            generation = parsed
    items = generation if isinstance(generation, list) else [generation]
    calls = []
    for i, item in enumerate(items):
        name, args = MALFORMED_TOOL_NAME, item
        if isinstance(item, dict) and isinstance(item.get("name"), str) and item["name"]:
            name, args = item["name"], item.get("arguments", item.get("parameters", {}))
        text = args if isinstance(args, str) else canonical_json(args)
        calls.append({"id": f"malformed_{i}", "type": "function",
                      "function": {"name": name[:64],
                                   "arguments": text[:MAX_FAILED_GENERATION_CHARS]}})
    return calls


def normalize_malformed_generation(status: int, body: dict[str, Any]) -> dict[str, Any] | None:
    error = body.get("error")
    if status != 400 or not isinstance(error, dict):
        return None
    if error.get("code") not in MALFORMED_GENERATION_CODES:
        return None
    return {
        "choices": [{"index": 0, "finish_reason": "tool_calls", "message": {
            "role": "assistant", "content": None,
            "tool_calls": _failed_calls(error.get("failed_generation", "")),
        }}],
        # Provider usage is not reported for refused generations; tokens are undercounted.
        "usage": {"prompt_tokens": 0, "completion_tokens": 0},
        "harness_normalized": {"http_status": status, "error": error},
    }


_SHARED: dict[tuple[str, str], tuple[RateLimiter, TokenPacer]] = {}


def shared_limits(provider: ProviderConfig, model: str) -> tuple[RateLimiter, TokenPacer]:
    """Provider limits are per account and model, not per client object."""
    key = (provider.name, model)
    if key not in _SHARED:
        clock = RealClock()
        _SHARED[key] = (RateLimiter(provider.rpm, clock), TokenPacer(provider.tpm, clock))
    return _SHARED[key]


class TokenPacer:
    """Waits for the provider's per-minute token window instead of provoking a 429."""

    def __init__(self, tpm: int, clock: Clock) -> None:
        self.tpm = tpm
        self.clock = clock
        self.remaining: int | None = None
        self.reset_at = 0.0

    def wait(self, estimate: int) -> None:
        if not self.tpm or self.remaining is None or estimate <= self.remaining:
            return
        gap = self.reset_at - self.clock.monotonic()
        if gap > 0:
            self.clock.sleep(min(gap, 60.0))

    def observe(self, resp: httpx.Response) -> None:
        if not self.tpm:
            return
        remaining = resp.headers.get("x-ratelimit-remaining-tokens")
        reset = parse_duration(resp.headers.get("x-ratelimit-reset-tokens"))
        if remaining is not None and remaining.isdigit() and reset is not None:
            self.remaining = int(remaining)
            self.reset_at = self.clock.monotonic() + reset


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
        if clock is None:
            self.limiter, self.pacer = shared_limits(provider, model)
        else:
            self.limiter, self.pacer = RateLimiter(provider.rpm, clock), TokenPacer(provider.tpm,
                                                                                    clock)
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
        self.pacer.wait(estimate_tokens(req.messages, req.tools))
        self.limiter.wait()
        if self.before_send is not None:
            self.before_send()
        try:
            resp = self._client.post("/chat/completions", json=req.body())
        except httpx.TimeoutException as exc:
            raise ModelCallError("timeout", type(exc).__name__) from None
        except httpx.TransportError as exc:
            raise ModelCallError("transport_error", type(exc).__name__) from None
        self.pacer.observe(resp)
        try:
            body = resp.json()
        except ValueError:
            body = None
        body = redact_accounts(body) if isinstance(body, dict) else None
        if body is not None and (normalized := normalize_malformed_generation(
                resp.status_code, body)) is not None:
            return parse_chat_response(normalized)
        error = body.get("error") if body else None
        error_text = str(error.get("message", "")) if isinstance(error, dict) else ""
        if resp.status_code == 413 or (
            resp.status_code == 429 and "request too large" in error_text.lower()
        ):
            raise ModelCallError(
                "request_too_large", error_text[:300] or "request exceeds provider token limit",
                http_status=resp.status_code, body=body,
            )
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
