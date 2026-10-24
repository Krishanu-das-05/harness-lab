"""Permission knob. allowlist / ask_first land Oct 31 as new classes behind this interface."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal, Protocol

from harnesslab.tools.base import ToolSpec
from harnesslab.types import ToolCall

if TYPE_CHECKING:
    from harnesslab.runtime import RunContext


@dataclass(frozen=True)
class Decision:
    kind: Literal["allow", "deny", "ask"]
    reason: str = ""


class PermissionPolicy(Protocol):
    name: str

    def decide(self, call: ToolCall, spec: ToolSpec, ctx: RunContext) -> Decision: ...


@dataclass(frozen=True)
class Approval:
    approved: bool
    reason: str = ""
    decided_by: str = "simulated"


class Approver(Protocol):
    def approve(self, call: ToolCall, spec: ToolSpec, ctx: RunContext) -> Approval: ...


class AllowAll:
    name = "allow_all"

    def decide(self, call: ToolCall, spec: ToolSpec, ctx: RunContext) -> Decision:
        return Decision("allow")
