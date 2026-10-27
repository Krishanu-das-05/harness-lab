"""Error-recovery knob: none, or retry with exponential backoff + tight timeouts (ADR-0010).

Provider rate limits are not part of this knob; the gateway absorbs them for every config
(ADR-0003). Waits go through the gateway's clock, so replay waits identically (instantly).
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING, Protocol, TypeVar

from harnesslab.errors import ModelCallError, ToolTimeout
from harnesslab.model.http_chat import SAFETY_CEILING_S

if TYPE_CHECKING:
    from harnesslab.config import Params
    from harnesslab.runtime import RunContext

T = TypeVar("T")


@dataclass(frozen=True)
class Timeouts:
    model_s: float
    tool_s: float


class RecoveryPolicy(Protocol):
    name: str
    timeouts: Timeouts

    def call_model(self, fn: Callable[[], T], ctx: RunContext) -> T: ...

    def call_tool(self, fn: Callable[[], T], ctx: RunContext) -> T: ...


class NoRecovery:
    """No retries; only the safety ceilings apply. Errors surface to the loop/orchestrator."""

    name = "none"
    timeouts = Timeouts(model_s=SAFETY_CEILING_S, tool_s=SAFETY_CEILING_S)

    def call_model(self, fn: Callable[[], T], ctx: RunContext) -> T:
        return fn()

    def call_tool(self, fn: Callable[[], T], ctx: RunContext) -> T:
        return fn()


def retryable_model_error(exc: ModelCallError) -> bool:
    """Transient failures only: timeouts, transport errors, injected faults, 5xx."""
    if exc.kind in ("timeout", "transport_error", "injected"):
        return True
    return exc.kind == "http_error" and (exc.http_status is None or exc.http_status >= 500)


class RetryRecovery:
    """Retry transient model errors and tool timeouts up to `max_retries` times each."""

    name = "retry"

    def __init__(self, params: Params) -> None:
        self.max_retries = params.max_retries
        self.base = params.backoff_base_s
        self.cap = params.backoff_max_s
        self.timeouts = Timeouts(model_s=params.model_timeout_s, tool_s=params.tool_timeout_s)

    def _wait(self, ctx: RunContext, what: str, attempt: int, error: str) -> None:
        delay = min(self.base * 2**attempt, self.cap)
        ctx.logger.event("retry", {"what": what, "attempt": attempt + 1, "error": error,
                                   "wait_s": delay})
        ctx.gateway.clock.sleep(delay)

    def call_model(self, fn: Callable[[], T], ctx: RunContext) -> T:
        for attempt in range(self.max_retries + 1):
            try:
                return fn()
            except ModelCallError as exc:
                if attempt == self.max_retries or not retryable_model_error(exc):
                    raise
                self._wait(ctx, "model", attempt, exc.kind)
        raise AssertionError("unreachable")

    def call_tool(self, fn: Callable[[], T], ctx: RunContext) -> T:
        for attempt in range(self.max_retries + 1):
            try:
                return fn()
            except ToolTimeout as exc:
                if attempt == self.max_retries:
                    raise
                self._wait(ctx, "tool", attempt, str(exc)[:200])
        raise AssertionError("unreachable")
