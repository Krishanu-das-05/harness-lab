"""Knob name -> policy instance. Unimplemented values fail loudly with the planned date."""

from __future__ import annotations

from dataclasses import dataclass

from harnesslab.config import HarnessConfig
from harnesslab.policies.loop import LoopStrategy, PlanExecuteLoop, ReactLoop, SinglePassLoop
from harnesslab.policies.permissions import (
    AllowAll,
    Allowlist,
    Approver,
    AskFirst,
    PermissionPolicy,
    SimulatedApprover,
)
from harnesslab.policies.recovery import NoRecovery, RecoveryPolicy
from harnesslab.policies.verification import NoVerifier, Verifier
from harnesslab.tools.registry import ALL_TOOLS

PLANNED = {
    ("context", "sliding_window"): "Nov 7",
    ("context", "compaction"): "Nov 7",
    ("verification", "verifier"): "Nov 14",
    ("recovery", "retry"): "Nov 14",
}


@dataclass
class Policies:
    loop: LoopStrategy
    permissions: PermissionPolicy
    approver: Approver | None
    verifier: Verifier
    recovery: RecoveryPolicy


def _missing(knob: str, value: str) -> NotImplementedError:
    when = PLANNED.get((knob, value), "a later session")
    return NotImplementedError(f"{knob}={value} is not implemented yet (planned: {when})")


def _allowlist(config: HarnessConfig) -> Allowlist:
    unknown = sorted(set(config.params.allowlist_tools) - set(ALL_TOOLS))
    if unknown:
        raise ValueError(f"allowlist_tools: unknown tools {unknown}")
    return Allowlist(config.params.allowlist_tools)


def build_policies(config: HarnessConfig) -> Policies:
    k = config.knobs
    loops = {"react": ReactLoop, "single_pass": SinglePassLoop, "plan_execute": PlanExecuteLoop}
    perms = {
        "allow_all": lambda: AllowAll(),
        "allowlist": lambda: _allowlist(config),
        "ask_first": lambda: AskFirst(),
    }
    if k.context != "full":  # "full" = RunContext.prepare_messages pass-through
        raise _missing("context", k.context)
    if k.verification != "none":
        raise _missing("verification", k.verification)
    if k.recovery != "none":
        raise _missing("recovery", k.recovery)
    return Policies(
        loop=loops[k.loop](),
        permissions=perms[k.permissions](),
        approver=SimulatedApprover() if k.permissions == "ask_first" else None,
        verifier=NoVerifier(),
        recovery=NoRecovery(),
    )
