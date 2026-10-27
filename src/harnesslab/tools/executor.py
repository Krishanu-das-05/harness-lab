"""One tool call: validate -> permission (+approver) -> recovery -> tool -> normalize -> log."""

from __future__ import annotations

import time
from typing import TYPE_CHECKING

from harnesslab.errors import ToolError, ToolTimeout
from harnesslab.tools.base import check_args
from harnesslab.tools.normalize import normalize_output, truncate
from harnesslab.tools.registry import ALL_TOOLS
from harnesslab.types import ToolCall, ToolResult

if TYPE_CHECKING:
    from harnesslab.runtime import RunContext


def execute_tool(call: ToolCall, ctx: RunContext) -> ToolResult:
    t0 = time.perf_counter()
    decision, reason, decided_by = "allow", None, "policy"
    toolset = ctx.task.toolset
    spec = ALL_TOOLS.get(call.name) if call.name in toolset else None
    if call.parse_error:
        ctx.logger.event("malformed_tool_call", {"tool": call.name, "error": call.parse_error})
        result = ToolResult("error", f"Error: {call.parse_error}. Send arguments as a JSON object.")
    elif spec is None:
        result = ToolResult(
            "error", f"Error: unknown tool {call.name!r}. Available tools: {', '.join(toolset)}"
        )
    elif err := check_args(spec, call.arguments):
        result = ToolResult("error", f"Error: {err}")
    else:
        d = ctx.policies.permissions.decide(call, spec, ctx)
        if d.kind == "ask":
            approver = ctx.policies.approver
            if approver is None:
                allowed, decision, reason = False, "ask_denied", "no approver configured"
            else:
                a = approver.approve(call, spec, ctx)
                allowed, reason, decided_by = a.approved, a.reason, a.decided_by
                decision = "ask_approved" if a.approved else "ask_denied"
        else:
            allowed, decision, reason = d.kind == "allow", d.kind, d.reason or None
        if not allowed:
            result = ToolResult("denied", f"Permission denied: {reason or 'not allowed by policy'}")
        else:
            timeout = ctx.policies.recovery.timeouts.tool_s

            def invoke() -> str:
                try:
                    ctx.tool_faults.check(call.name)
                except ToolTimeout as fault:
                    ctx.logger.event("fault_injected", {"tool": call.name, "error": str(fault)})
                    raise
                return spec.fn(ctx.sandbox, call.arguments, timeout)

            try:
                text = ctx.policies.recovery.call_tool(invoke, ctx)
                result = ToolResult("ok", text)
            except ToolTimeout as exc:
                result = ToolResult("timeout", f"Error: {exc}")
            except ToolError as exc:
                result = ToolResult("error", f"Error: {exc}")
            except Exception as exc:  # the tool itself crashed: the loop stops the run
                name = type(exc).__name__
                result = ToolResult("error", f"Error: tool crashed ({name})", fatal=name)
    full_len = len(result.text)
    result = ToolResult(
        result.status,
        truncate(normalize_output(result.text, ctx.sandbox.work, ctx.sandbox.tmp)),
        result.fatal,
    )
    ctx.logger.tool_call(
        call=call, decision=decision, decision_reason=reason, decided_by=decided_by,
        result=result, full_len=full_len, duration_ms=int((time.perf_counter() - t0) * 1000),
    )
    return result


def record_not_executed(call: ToolCall, reason: str, ctx: RunContext) -> ToolResult:
    """The model asked for this call but the run already stopped: record that explicitly."""
    result = ToolResult("not_executed", f"not executed: {reason}")
    ctx.logger.tool_call(
        call=call, decision="not_executed", decision_reason=reason, decided_by="loop",
        result=result, full_len=len(result.text), duration_ms=0,
    )
    return result
