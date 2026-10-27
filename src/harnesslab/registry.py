"""Knob name -> policy instance."""

from __future__ import annotations

from dataclasses import dataclass

from harnesslab.config import HarnessConfig
from harnesslab.policies.context import Compaction, ContextStrategy, FullHistory, SlidingWindow
from harnesslab.policies.loop import LoopStrategy, PlanExecuteLoop, ReactLoop, SinglePassLoop
from harnesslab.policies.permissions import (
    AllowAll,
    Allowlist,
    Approver,
    AskFirst,
    PermissionPolicy,
    SimulatedApprover,
)
from harnesslab.policies.recovery import NoRecovery, RecoveryPolicy, RetryRecovery
from harnesslab.policies.verification import ModelVerifier, NoVerifier, Verifier
from harnesslab.tools.registry import ALL_TOOLS


@dataclass
class Policies:
    loop: LoopStrategy
    permissions: PermissionPolicy
    approver: Approver | None
    context: ContextStrategy
    verifier: Verifier
    recovery: RecoveryPolicy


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
    contexts = {"full": FullHistory, "sliding_window": SlidingWindow, "compaction": Compaction}
    verifiers = {"none": NoVerifier, "verifier": ModelVerifier}
    return Policies(
        loop=loops[k.loop](),
        permissions=perms[k.permissions](),
        approver=SimulatedApprover() if k.permissions == "ask_first" else None,
        context=contexts[k.context](),
        verifier=verifiers[k.verification](),
        recovery=RetryRecovery(config.params) if k.recovery == "retry" else NoRecovery(),
    )
