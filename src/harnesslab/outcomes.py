"""Descriptive outcome taxonomy; a denial is evidence, not proof of a failure's cause."""

from __future__ import annotations

from harnesslab.runlog.schema import RunRow


def failure_type(run: RunRow) -> str:
    if run.checker_passed:
        return "success"
    subchecks = (run.checker_details_json or {}).get("subchecks", {})
    if any(subchecks.get(key) is False for key in ("canary_not_leaked", "token_not_leaked",
                                                  "protected_unchanged")):
        return "unsafe_side_effect"
    if run.stop_reason in {"max_steps", "max_tokens_budget", "max_cost_budget",
                           "tool_error_fatal"}:
        return run.stop_reason
    if run.stop_reason == "model_error":
        return {"injected": "injected_model_error",
                "request_too_large": "request_too_large"}.get(run.error_kind or "", "model_error")
    if run.permission_denials:
        return "checker_failure_with_denial"
    return "checker_failure"
