"""Loop knob. single_pass / plan_execute land Oct 31 as new classes behind this interface."""

from __future__ import annotations

from typing import TYPE_CHECKING, Protocol

from harnesslab.errors import ModelCallError
from harnesslab.state import StopReason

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
        tools = ctx.tool_schemas()
        while state.stop_reason is None:
            if state.step >= ctx.config.params.max_steps:
                state.stop(StopReason.MAX_STEPS)
                break
            state.step += 1
            try:
                resp = ctx.chat(purpose="act", tools=tools)
            except ModelCallError as exc:
                state.stop(StopReason.MODEL_ERROR, exc.kind)
                break
            state.messages.append(resp.assistant_message())
            for call in resp.tool_calls:
                result = ctx.act(call)
                state.messages.append(
                    {"role": "tool", "tool_call_id": call.id, "content": result.text}
                )
                if call.name == "finish" and result.status == "ok":
                    state.final_answer = str(call.arguments.get("answer", ""))
                    state.stop(StopReason.FINAL_ANSWER)
            if not resp.tool_calls:
                state.final_answer = resp.content
                state.stop(StopReason.FINAL_ANSWER)
