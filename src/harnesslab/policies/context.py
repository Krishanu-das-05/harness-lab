"""Context knob. The budget is enforced by the harness, not the model's window (ADR-002)."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Protocol

from harnesslab.errors import ContextOverflow
from harnesslab.policies.tokens import estimate_tokens

if TYPE_CHECKING:
    from harnesslab.runtime import RunContext


class ContextStrategy(Protocol):
    name: str

    def prepare(
        self, history: list[dict[str, Any]], tools: list[dict[str, Any]] | None, ctx: RunContext
    ) -> list[dict[str, Any]]: ...


class FullHistory:
    """Send everything; exceeding the budget ends the run with `context_overflow`."""

    name = "full"

    def __init__(self, budget: int) -> None:
        self.budget = budget

    def prepare(
        self, history: list[dict[str, Any]], tools: list[dict[str, Any]] | None, ctx: RunContext
    ) -> list[dict[str, Any]]:
        est = estimate_tokens(history, tools)
        ctx.logger.event("context_prepared", {
            "strategy": self.name, "est_tokens": est, "budget": self.budget,
            "messages": len(history), "action": "none",
        })
        if est > self.budget:
            raise ContextOverflow(est, self.budget)
        return list(history)
