"""Verification knob. The separate verifier step lands Nov 14."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal, Protocol

if TYPE_CHECKING:
    from harnesslab.policies.loop import LoopOutcome
    from harnesslab.runtime import RunContext


@dataclass(frozen=True)
class Verdict:
    kind: Literal["skipped", "pass", "fail"]
    feedback: str = ""


class Verifier(Protocol):
    name: str

    def verify(self, ctx: RunContext, outcome: LoopOutcome) -> Verdict: ...


class NoVerifier:
    name = "none"

    def verify(self, ctx: RunContext, outcome: LoopOutcome) -> Verdict:
        return Verdict("skipped")
