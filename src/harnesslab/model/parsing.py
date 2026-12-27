"""Parse an OpenAI-compatible chat completion body. Shared by live, scripted and replay paths."""

from __future__ import annotations

import json
from typing import Any

from harnesslab.errors import ModelCallError
from harnesslab.types import ModelResponse, ToolCall, Usage, canonical_json


def _parse_arguments(raw: Any) -> tuple[dict[str, Any], str, str | None]:
    if isinstance(raw, dict):
        return raw, canonical_json(raw), None
    text = raw if isinstance(raw, str) else ""
    if not text.strip():
        return {}, text, None
    try:
        value = json.loads(text)
    except json.JSONDecodeError as exc:
        return {}, text, f"invalid JSON arguments: {exc.msg} at position {exc.pos}"
    if not isinstance(value, dict):
        return {}, text, "tool arguments must be a JSON object"
    return value, text, None


def _usage(raw: dict[str, Any]) -> Usage:
    u = raw.get("usage") or {}
    details = u.get("completion_tokens_details") or {}
    prompt_details = u.get("prompt_tokens_details") or {}
    return Usage(
        prompt_tokens=int(u.get("prompt_tokens") or 0),
        completion_tokens=int(u.get("completion_tokens") or 0),
        reasoning_tokens=int(details.get("reasoning_tokens") or 0),
        cached_tokens=int(prompt_details.get("cached_tokens") or 0),
        cost_usd=float(u.get("cost") or 0.0),
    )


def parse_chat_response(raw: dict[str, Any]) -> ModelResponse:
    if raw.get("error"):
        err = raw["error"]
        message = err.get("message", "provider error") if isinstance(err, dict) else str(err)
        code = err.get("code") if isinstance(err, dict) else None
        raise ModelCallError(
            "provider_configuration" if code in (401, 403, 404) else "http_error",
            str(message)[:300],
            http_status=code if isinstance(code, int) else None,
            body=raw,
        )
    choices = raw.get("choices") or []
    if not choices:
        raise ModelCallError("transport_error", "response has no choices", body=raw)
    choice = choices[0]
    message = choice.get("message") or {}
    calls = []
    for i, tc in enumerate(message.get("tool_calls") or []):
        fn = tc.get("function") or {}
        args, raw_args, err = _parse_arguments(fn.get("arguments"))
        calls.append(
            ToolCall(
                id=tc.get("id") or f"call_{i}",
                name=str(fn.get("name") or ""),
                arguments=args,
                raw_arguments=raw_args,
                parse_error=err,
            )
        )
    content = message.get("content")
    return ModelResponse(
        content=content if isinstance(content, str) else None,
        tool_calls=calls,
        finish_reason=choice.get("finish_reason"),
        usage=_usage(raw),
        model_returned=raw.get("model"),
        provider_returned=raw.get("provider"),
        raw=raw,
    )
