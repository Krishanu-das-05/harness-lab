"""All mutable loop state for one run lives in RunState. Stop reasons are an explicit enum."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import Any


class StopReason(StrEnum):
    FINAL_ANSWER = "final_answer"
    MAX_STEPS = "max_steps"
    MAX_TOKENS_BUDGET = "max_tokens_budget"
    MAX_COST_BUDGET = "max_cost_budget"
    MODEL_ERROR = "model_error"
    TOOL_ERROR_FATAL = "tool_error_fatal"


@dataclass
class RunState:
    messages: list[dict[str, Any]]
    step: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    cost_usd: float = 0.0
    final_answer: str | None = None
    stop_reason: StopReason | None = None
    error_kind: str | None = None

    @property
    def total_tokens(self) -> int:
        return self.prompt_tokens + self.completion_tokens

    def budget_stop(self, max_run_tokens: int, max_run_cost_usd: float) -> StopReason | None:
        if self.total_tokens > max_run_tokens:
            return StopReason.MAX_TOKENS_BUDGET
        if self.cost_usd > max_run_cost_usd:
            return StopReason.MAX_COST_BUDGET
        return None

    def stop(self, reason: StopReason, error_kind: str | None = None) -> None:
        """The first stop wins; later calls are ignored."""
        if self.stop_reason is None:
            self.stop_reason = reason
            self.error_kind = error_kind

    def resume(self) -> None:
        """Clear the stop so the loop can continue (only after a verifier FAIL verdict).
        The previous final answer stays until the loop produces a new one."""
        self.stop_reason = None
        self.error_kind = None
