"""Error-recovery knob. `retry` (backoff + tight timeouts) lands Nov 14."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING, Protocol, TypeVar

from harnesslab.model.http_chat import SAFETY_CEILING_S

if TYPE_CHECKING:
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
