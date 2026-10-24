"""Loop knob. single_pass / plan_execute land Oct 31 as new classes behind this interface."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal, Protocol

if TYPE_CHECKING:
    from harnesslab.runtime import RunContext

LoopStatus = Literal["finished", "step_limit"]


@dataclass
class LoopOutcome:
    status: LoopStatus
    final_answer: str | None
    steps: int


class LoopStrategy(Protocol):
    name: str

    def run(self, ctx: RunContext, feedback: str | None = None) -> LoopOutcome: ...


class ReactLoop:
    """Call the model, run its tool calls, append observations, repeat until finish."""

    name = "react"

    def run(self, ctx: RunContext, feedback: str | None = None) -> LoopOutcome:
        if feedback:
            ctx.history.append({"role": "user", "content": f"Reviewer feedback:\n{feedback}"})
        tools = ctx.tool_schemas()
        max_steps = ctx.config.params.max_steps
        for step in range(max_steps):
            ctx.begin_step(step)
            resp = ctx.chat(ctx.history, purpose="act", tools=tools)
            ctx.history.append(resp.assistant_message())
            if not resp.tool_calls:
                return LoopOutcome("finished", resp.content, step + 1)
            final: str | None = None
            for call in resp.tool_calls:
                result = ctx.act(call)
                ctx.history.append(
                    {"role": "tool", "tool_call_id": call.id, "content": result.text}
                )
                if call.name == "finish" and result.status == "ok":
                    final = str(call.arguments.get("answer", ""))
            if final is not None:
                return LoopOutcome("finished", final, step + 1)
        return LoopOutcome("step_limit", None, max_steps)
