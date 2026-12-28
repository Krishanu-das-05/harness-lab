"""Run-log rows -> JSON-ready dicts for the API and the static export."""

from __future__ import annotations

from datetime import UTC
from typing import Any

from harnesslab.outcomes import failure_type
from harnesslab.runlog.schema import ConfigRow, RunRow

RUN_FIELDS = (
    "run_id", "eval_id", "config_id", "task_id", "repeat_idx", "mode", "origin", "status",
    "stop_reason", "error_kind", "checker_passed", "final_answer", "verifier_verdict",
    "started_at", "ended_at", "wall_ms", "model_ms", "tool_ms", "model_calls", "tool_calls",
    "steps", "prompt_tokens", "completion_tokens", "notional_cost_usd", "retries",
    "infra_retries", "faults_injected", "permission_denials", "approvals_requested",
    "malformed_tool_calls", "superseded", "certified_version", "harness_version", "git_sha",
)


def run_summary(run: RunRow, config: ConfigRow | None = None) -> dict[str, Any]:
    out: dict[str, Any] = {k: getattr(run, k) for k in RUN_FIELDS}
    out["failure_type"] = failure_type(run)
    for k in ("started_at", "ended_at"):
        value = out[k]
        if value is not None and value.tzinfo is None:
            value = value.replace(tzinfo=UTC)  # SQLite drops the timezone of stored UTC values.
        out[k] = value.isoformat() if value is not None else None
    if config is not None:
        out["config_name"] = config.name
        out["knobs"] = config.knobs_json
        out["model"] = config.model_id
    return out


def _message(response: dict[str, Any] | None) -> dict[str, Any]:
    if not response:
        return {}
    return ((response.get("choices") or [{}])[0] or {}).get("message") or {}


def timeline_item(item: dict[str, Any]) -> dict[str, Any]:
    """Compact, UI-friendly timeline entry (raw request bodies are served separately)."""
    if item["kind"] == "model_call":
        msg = _message(item.get("response"))
        calls = []
        for tc in msg.get("tool_calls") or []:
            fn = tc.get("function") or {}
            calls.append({"id": tc.get("id"), "name": fn.get("name"),
                          "arguments": fn.get("arguments")})
        return {
            "seq": item["seq"], "kind": "model_call", "purpose": item["purpose"],
            "status": item["status"], "latency_ms": item["latency_ms"],
            "prompt_tokens": item["prompt_tokens"],
            "completion_tokens": item.get("completion_tokens", 0),
            "est_prompt_tokens": item["est_prompt_tokens"], "content": msg.get("content"),
            "reasoning": msg.get("reasoning"), "tool_calls": calls, "error": item.get("error"),
        }
    return item
