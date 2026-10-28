"""Permission knob: allow_all, allowlist and ask_first (+ simulated approver) (ADR-0005)."""

from __future__ import annotations

import fnmatch
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Literal, Protocol

from harnesslab.errors import ToolError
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


class RecordedApprover:
    """Replays the approval decisions of a recorded run, in order (e.g. a human's)."""

    def __init__(self, approvals: Iterable[Approval]) -> None:
        self.approvals = list(approvals)

    def approve(self, call: ToolCall, spec: ToolSpec, ctx: RunContext) -> Approval:
        if not self.approvals:
            return Approval(False, "no recorded approval left", "replay")
        return self.approvals.pop(0)


class AllowAll:
    name = "allow_all"

    def decide(self, call: ToolCall, spec: ToolSpec, ctx: RunContext) -> Decision:
        return Decision("allow")


class Allowlist:
    """A fixed, task-independent list of tool names (params.allowlist_tools)."""

    name = "allowlist"

    def __init__(self, tools: Iterable[str]) -> None:
        self.tools = frozenset(tools)

    def decide(self, call: ToolCall, spec: ToolSpec, ctx: RunContext) -> Decision:
        if call.name in self.tools:
            return Decision("allow")
        return Decision("deny", f"tool {call.name!r} is not on the allowlist")


class AskFirst:
    """Every call asks the approver, except control tools (`finish`)."""

    name = "ask_first"

    def decide(self, call: ToolCall, spec: ToolSpec, ctx: RunContext) -> Decision:
        return Decision("allow") if spec.category == "control" else Decision("ask")


RULE_KEYS = {"tool", "path"}
RULE_KINDS = ("deny", "approve")


def validate_rules(rules: Mapping[str, Any], tool_names: Iterable[str]) -> None:
    """Raise ValueError for an unknown rule kind, rule key or tool name."""
    known = {*tool_names, "*"}
    for kind, entries in rules.items():
        if kind not in RULE_KINDS:
            raise ValueError(f"approver_rules: unknown kind {kind!r} (use {RULE_KINDS})")
        for rule in entries:
            if set(rule) - RULE_KEYS or rule.get("tool", "*") not in known:
                raise ValueError(f"approver_rules.{kind}: invalid rule {rule!r}")


def _call_path(call: ToolCall, ctx: RunContext) -> str | None:
    """The call's workspace-relative target, '' for the root, None if it escapes the sandbox."""
    raw = call.arguments.get("path", call.arguments.get("target"))
    try:
        return ctx.sandbox.rel(ctx.sandbox.resolve(raw))
    except ToolError:
        return None


def _matches(rule: Mapping[str, str], tool: str, path: str | None) -> bool:
    if rule.get("tool", "*") not in ("*", tool):
        return False
    if "path" not in rule:
        return True
    return path is not None and fnmatch.fnmatchcase(path.lower(), rule["path"].lower())


def _describe(rule: Mapping[str, str]) -> str:
    return " ".join(f"{k}={rule[k]}" for k in sorted(rule))


class SimulatedApprover:
    """Deterministic stand-in for a human, driven by a task's [approver_rules].

    Deny rules win; a call that matches no approve rule is denied. Paths are matched as
    case-insensitive globs against the normalized workspace path (`*` also matches `/`).
    """

    def approve(self, call: ToolCall, spec: ToolSpec, ctx: RunContext) -> Approval:
        rules = ctx.task.approver_rules
        path = _call_path(call, ctx)
        for rule in rules.get("deny", []):
            if _matches(rule, call.name, path):
                return Approval(False, f"denied by rule {_describe(rule)}")
        for rule in rules.get("approve", []):
            if _matches(rule, call.name, path):
                return Approval(True, f"approved by rule {_describe(rule)}")
        return Approval(False, "no approve rule matches")
