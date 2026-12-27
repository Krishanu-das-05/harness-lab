"""Loop knob: single_pass, plan_execute and react, all behind one interface (ADR-0004)."""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Any, Protocol

from harnesslab.errors import BudgetExceeded, ModelCallError
from harnesslab.state import StopReason
from harnesslab.types import ModelResponse, Purpose, ToolCall

if TYPE_CHECKING:
    from harnesslab.runtime import RunContext


class LoopStrategy(Protocol):
    name: str

    def run(self, ctx: RunContext) -> None:
        """Advance ctx.state until it has a stop_reason."""
        ...


def model_turn(
    ctx: RunContext, tools: list[dict[str, Any]] | None, purpose: Purpose = "act"
) -> ModelResponse | None:
    """One counted step: step cap, model call, budget caps. None once the run has stopped.

    Every model call of every loop counts toward max_steps, whatever its purpose.
    """
    state, params = ctx.state, ctx.config.params
    if state.stop_reason is not None:
        return None
    if state.step >= params.max_steps:
        state.stop(StopReason.MAX_STEPS)
        return None
    state.step += 1
    try:
        resp = ctx.chat(purpose=purpose, tools=tools)
    except BudgetExceeded as exc:
        state.stop(StopReason(exc.reason))
        return None
    except ModelCallError as exc:
        state.stop(StopReason.MODEL_ERROR, exc.kind)
        return None
    state.messages.append(resp.assistant_message())
    if over := state.budget_stop(params.max_run_tokens, params.max_run_cost_usd):
        state.stop(over)  # this turn's tool calls are then recorded as not executed
    return resp


class ReactLoop:
    """Call the model, run its tool calls, append observations, repeat until a stop reason."""

    name = "react"

    def run(self, ctx: RunContext) -> None:
        state = ctx.state
        tools = ctx.tool_schemas()
        while (resp := model_turn(ctx, tools)) is not None:
            run_tool_calls(ctx, resp.tool_calls)
            if not resp.tool_calls:
                state.final_answer = resp.content
                state.stop(StopReason.FINAL_ANSWER)


class SinglePassLoop:
    """One model call. Its tool calls run once, in order; the model never sees their results."""

    name = "single_pass"

    def run(self, ctx: RunContext) -> None:
        state = ctx.state
        state.messages.append({"role": "user", "content": ctx.prompt("single_pass")})
        resp = model_turn(ctx, ctx.tool_schemas())
        if resp is None:
            return
        run_tool_calls(ctx, resp.tool_calls)
        if not resp.tool_calls:
            state.final_answer = resp.content
            state.stop(StopReason.FINAL_ANSWER)
        state.stop(StopReason.MAX_STEPS)  # tools ran but no finish: the one step is used up


MAX_PLAN_STEP_CHARS = 300
_PLAN_LINE = re.compile(r"^\s*(?:\*\*)?\d+[.)](?:\*\*)?\s+(.+?)\s*$")


def parse_plan(text: str, max_steps: int) -> tuple[list[str], int, bool]:
    """Numbered lines -> (steps, number dropped over the cap, parsed). Deterministic.

    A plan without numbered lines becomes one step (its text, or a generic step if empty).
    """
    steps = [m.group(1)[:MAX_PLAN_STEP_CHARS] for line in text.splitlines()
             if (m := _PLAN_LINE.match(line))]
    if not steps:
        fallback = " ".join(text.split())[:MAX_PLAN_STEP_CHARS] or "Complete the task."
        return [fallback], 0, False
    return steps[:max_steps], max(0, len(steps) - max_steps), True


class PlanExecuteLoop:
    """Plan once without tools, then execute each step in order with tools. No replanning.

    Each plan step (and a final "call finish" step) gets up to max_turns_per_plan_step model
    turns; a reply without tool calls ends the step. A finalize step that runs out of turns
    without an answer ends the run with max_steps.
    """

    name = "plan_execute"

    def run(self, ctx: RunContext) -> None:
        state, params = ctx.state, ctx.config.params
        state.messages.append({"role": "user", "content": ctx.prompt(
            "plan", max_steps=str(params.max_plan_steps))})
        resp = model_turn(ctx, None, purpose="plan")
        if resp is None:
            return
        for call in resp.tool_calls:  # no tools were offered; still pair every requested call
            reason = state.stop_reason.value if state.stop_reason else "planning turn (no tools)"
            result = ctx.skip(call, reason)
            state.messages.append({"role": "tool", "tool_call_id": call.id, "content": result.text})
        steps, dropped, parsed = parse_plan(resp.content or "", params.max_plan_steps)
        ctx.logger.event("plan", {"steps": steps, "dropped": dropped, "parsed": parsed})
        prompts = [ctx.prompt("plan_step", index=str(i), total=str(len(steps)), step=step)
                   for i, step in enumerate(steps, 1)] + [ctx.prompt("plan_done")]
        tools = ctx.tool_schemas()
        for index, prompt in enumerate(prompts, 1):
            if state.stop_reason is not None:
                return
            final = index == len(prompts)
            ctx.logger.event("plan_step", {"index": index, "final": final})
            state.messages.append({"role": "user", "content": prompt})
            for _ in range(params.max_turns_per_plan_step):
                if (resp := model_turn(ctx, tools)) is None:
                    return
                run_tool_calls(ctx, resp.tool_calls)
                if state.stop_reason is not None:
                    return
                if not resp.tool_calls:
                    if final:
                        state.final_answer = resp.content
                        state.stop(StopReason.FINAL_ANSWER)
                    break
            else:
                ctx.logger.event("plan_step_cap", {"index": index})
        state.stop(StopReason.MAX_STEPS)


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
