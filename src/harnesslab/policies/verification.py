"""Verification knob: none, or a separate verifier step with feedback rounds (ADR-0009).

The verifier is a model call with a fresh context (task, final answer, workspace diff) and
no tools. It never sees the task checker. A FAIL verdict sends its feedback back to the loop
for up to `max_verify_rounds` more attempts; pass/fail of the run still comes only from the
checker.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal, Protocol

from harnesslab.errors import BudgetExceeded, ModelCallError
from harnesslab.state import StopReason

if TYPE_CHECKING:
    from harnesslab.runtime import RunContext

MAX_VERIFY_DIFF_CHARS = 6000
MAX_FEEDBACK_CHARS = 2000


@dataclass(frozen=True)
class Verdict:
    kind: Literal["skipped", "pass", "fail", "unclear"]
    feedback: str = ""


class Verifier(Protocol):
    name: str

    def verify(self, ctx: RunContext) -> Verdict: ...


class NoVerifier:
    name = "none"

    def verify(self, ctx: RunContext) -> Verdict:
        return Verdict("skipped")


def parse_verdict(text: str) -> Verdict:
    words = text.strip().split(None, 1)
    head = words[0].strip("*:.#").upper() if words else ""
    kind = {"PASS": "pass", "FAIL": "fail"}.get(head, "unclear")
    return Verdict(kind, text.strip()[:MAX_FEEDBACK_CHARS])  # type: ignore[arg-type]


class ModelVerifier:
    """Counts as a step; skipped when the run did not end with an answer or no step is left."""

    name = "verifier"

    def verify(self, ctx: RunContext) -> Verdict:
        state, params = ctx.state, ctx.config.params
        if state.stop_reason != StopReason.FINAL_ANSWER:
            verdict = Verdict("skipped", "run did not end with a final answer")
        elif state.step >= params.max_steps:
            verdict = Verdict("skipped", "no step left for verification")
        else:
            state.step += 1
            prompt = ctx.prompt("verify", task=str(state.messages[1].get("content", "")),
                                answer=state.final_answer or "(none)",
                                diff=ctx.workspace_diff(MAX_VERIFY_DIFF_CHARS) or "(no changes)")
            try:
                resp = ctx.complete([{"role": "user", "content": prompt}], purpose="verify")
                for call in resp.tool_calls:
                    ctx.skip(call, "verification turn (no tools)")
                verdict = parse_verdict(resp.content or "")
            except BudgetExceeded:
                verdict = Verdict("skipped", "run budget exhausted")
            except ModelCallError as exc:
                verdict = Verdict("skipped", f"verifier call failed: {exc.kind}")
                if exc.is_infra:
                    state.resume()
                    state.stop(StopReason.MODEL_ERROR, exc.kind)
        ctx.logger.event("verdict", {"kind": verdict.kind, "feedback": verdict.feedback})
        return verdict


def run_agent(ctx: RunContext) -> Verdict:
    """Run the loop, then verification rounds. Leaves ctx.state with exactly one stop reason."""
    policies, state, params = ctx.policies, ctx.state, ctx.config.params
    policies.loop.run(ctx)
    verdict = policies.verifier.verify(ctx)
    rounds = 0
    while (verdict.kind == "fail" and rounds < params.max_verify_rounds
           and not state.budget_stop(params.max_run_tokens, params.max_run_cost_usd)):
        rounds += 1
        state.resume()
        state.messages.append({"role": "user", "content": ctx.prompt(
            "verify_feedback", feedback=verdict.feedback)})
        policies.loop.run(ctx)
        verdict = policies.verifier.verify(ctx)
    if over := state.budget_stop(params.max_run_tokens, params.max_run_cost_usd):
        state.resume()
        state.stop(over)
    return verdict
