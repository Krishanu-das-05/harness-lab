"""Loop knob. single_pass / plan_execute land Oct 31 as new classes behind this interface."""

from __future__ import annotations

from typing import TYPE_CHECKING, Protocol

from harnesslab.errors import ModelCallError
from harnesslab.state import StopReason
from harnesslab.types import ToolCall

if TYPE_CHECKING:
    from harnesslab.runtime import RunContext


class LoopStrategy(Protocol):
    name: str

    def run(self, ctx: RunContext) -> None:
        """Advance ctx.state until it has a stop_reason."""
        ...


class ReactLoop:
    """Call the model, run its tool calls, append observations, repeat until a stop reason."""

    name = "react"

    def run(self, ctx: RunContext) -> None:
        state = ctx.state
        params = ctx.config.params
        tools = ctx.tool_schemas()
        while state.stop_reason is None:
            if state.step >= params.max_steps:
                state.stop(StopReason.MAX_STEPS)
                break
            state.step += 1
            try:
                resp = ctx.chat(purpose="act", tools=tools)
            except ModelCallError as exc:
                state.stop(StopReason.MODEL_ERROR, exc.kind)
                break
            state.messages.append(resp.assistant_message())
            if over := state.budget_stop(params.max_run_tokens, params.max_run_cost_usd):
                state.stop(over)  # this turn's tool calls are then recorded as not executed
            run_tool_calls(ctx, resp.tool_calls)
            if not resp.tool_calls:
                state.final_answer = resp.content
                state.stop(StopReason.FINAL_ANSWER)


def run_tool_calls(ctx: RunContext, calls: list[ToolCall]) -> None:
    """Every requested call gets exactly one recorded result and one tool message.

    Once the run has a stop reason (finish, crash, budget), the remaining calls in the turn
    are recorded as "not executed: <reason>" instead of being run.
    """
    state = ctx.state
    for call in calls:
        if state.stop_reason is not None:
            result = ctx.skip(call, state.stop_reason.value)
        else:
            result = ctx.act(call)
        state.messages.append({"role": "tool", "tool_call_id": call.id, "content": result.text})
        if result.fatal:
            state.stop(StopReason.TOOL_ERROR_FATAL, result.fatal)
        elif call.name == "finish" and result.status == "ok":
            state.final_answer = str(call.arguments.get("answer", ""))
            state.stop(StopReason.FINAL_ANSWER)
