"""Knob name -> policy instance. Unimplemented values fail loudly with the planned date."""

from __future__ import annotations

from dataclasses import dataclass

from harnesslab.config import HarnessConfig
from harnesslab.policies.context import ContextStrategy, FullHistory
from harnesslab.policies.loop import LoopStrategy, ReactLoop
from harnesslab.policies.permissions import AllowAll, Approver, PermissionPolicy
from harnesslab.policies.recovery import NoRecovery, RecoveryPolicy
from harnesslab.policies.verification import NoVerifier, Verifier

PLANNED = {
    ("loop", "single_pass"): "Oct 31",
    ("loop", "plan_execute"): "Oct 31",
    ("permissions", "allowlist"): "Oct 31",
    ("permissions", "ask_first"): "Oct 31",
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
    context: ContextStrategy
    verifier: Verifier
    recovery: RecoveryPolicy


def _missing(knob: str, value: str) -> NotImplementedError:
    when = PLANNED.get((knob, value), "a later session")
    return NotImplementedError(f"{knob}={value} is not implemented yet (planned: {when})")


def build_policies(config: HarnessConfig) -> Policies:
    k, p = config.knobs, config.params
    loops = {"react": ReactLoop}
    perms = {"allow_all": AllowAll}
    if k.loop not in loops:
        raise _missing("loop", k.loop)
    if k.permissions not in perms:
        raise _missing("permissions", k.permissions)
    if k.context != "full":
        raise _missing("context", k.context)
    if k.verification != "none":
        raise _missing("verification", k.verification)
    if k.recovery != "none":
        raise _missing("recovery", k.recovery)
    return Policies(
        loop=loops[k.loop](),
        permissions=perms[k.permissions](),
        approver=None,
        context=FullHistory(p.context_budget_tokens),
        verifier=NoVerifier(),
        recovery=NoRecovery(),
    )
