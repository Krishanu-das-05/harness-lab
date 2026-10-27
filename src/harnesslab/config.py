"""Harness configs: five knob names + params + model + prompt version, identified by a hash."""

from __future__ import annotations

import tomllib
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from harnesslab.promptlib import prompts_digest
from harnesslab.types import canonical_json, sha256_hex

LoopName = Literal["single_pass", "plan_execute", "react"]
PermissionName = Literal["allow_all", "allowlist", "ask_first"]
ContextName = Literal["full", "sliding_window", "compaction"]
VerificationName = Literal["none", "verifier"]
RecoveryName = Literal["none", "retry"]


class Knobs(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    loop: LoopName
    permissions: PermissionName
    context: ContextName
    verification: VerificationName
    recovery: RecoveryName


DEFAULT_ALLOWLIST = ("list_dir", "read_file", "search", "edit_file", "write_file", "run_tests",
                     "finish")


class Params(BaseModel):
    """Only parameters the current code uses. Future knobs add theirs when they land.

    Knob-specific parameters (KNOB_PARAMS) count toward config_id only while their knob value
    is active, so adding a knob never changes the identity of existing configs (ADR-0002).
    """

    model_config = ConfigDict(extra="forbid", frozen=True)
    max_steps: int = Field(12, ge=1, le=50)  # model calls per run, any purpose
    max_tokens: int = Field(2048, ge=64, le=16384)  # per model call
    max_run_tokens: int = Field(150_000, ge=1_000)  # prompt + completion, whole run
    max_run_cost_usd: float = Field(0.01, ge=0)  # provider-reported cost, whole run
    max_plan_steps: int = Field(6, ge=1, le=10)
    max_turns_per_plan_step: int = Field(4, ge=1, le=10)
    allowlist_tools: list[str] = Field(default_factory=lambda: list(DEFAULT_ALLOWLIST))
    context_budget_tokens: int = Field(6000, ge=1_000)  # estimated prompt tokens per call
    compact_keep_units: int = Field(2, ge=1, le=10)  # newest history units kept verbatim
    compact_max_tokens: int = Field(512, ge=64, le=4096)  # summary length cap
    max_verify_rounds: int = Field(1, ge=0, le=3)  # feedback rounds after a "fail" verdict
    max_retries: int = Field(2, ge=0, le=5)  # per model call / tool call
    backoff_base_s: float = Field(2.0, ge=0)
    backoff_max_s: float = Field(30.0, ge=0)
    model_timeout_s: float = Field(60.0, gt=0, le=300)
    tool_timeout_s: float = Field(30.0, gt=0, le=300)


KNOB_PARAMS: dict[tuple[str, str], tuple[str, ...]] = {
    ("loop", "plan_execute"): ("max_plan_steps", "max_turns_per_plan_step"),
    ("permissions", "allowlist"): ("allowlist_tools",),
    ("context", "sliding_window"): ("context_budget_tokens",),
    ("context", "compaction"): ("context_budget_tokens", "compact_keep_units",
                                "compact_max_tokens"),
    ("verification", "verifier"): ("max_verify_rounds",),
    ("recovery", "retry"): ("max_retries", "backoff_base_s", "backoff_max_s", "model_timeout_s",
                            "tool_timeout_s"),
}
# Prompt files (by stem) that only some knob values use. Every other file is shared.
KNOB_PROMPTS: dict[tuple[str, str], tuple[str, ...]] = {
    ("loop", "single_pass"): ("single_pass",),
    ("loop", "plan_execute"): ("plan", "plan_step", "plan_done"),
    ("context", "sliding_window"): ("window_note",),
    ("context", "compaction"): ("window_note", "compact", "compact_summary"),
    ("verification", "verifier"): ("verify", "verify_feedback"),
}


def _inactive(table: dict[tuple[str, str], tuple[str, ...]], knobs: Knobs) -> frozenset[str]:
    active = knobs.model_dump()
    scoped = {n for names in table.values() for n in names}
    used = {n for (knob, value), names in table.items() if active[knob] == value for n in names}
    return frozenset(scoped - used)


class HarnessConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    name: str
    provider: Literal["openrouter", "groq", "scripted"]
    model: str
    prompt_version: str = "v1"
    role: Literal["eval", "assistant", "demo"] = "eval"
    knobs: Knobs
    params: Params = Params()

    @property
    def prompts_digest(self) -> str:
        return prompts_digest(self.prompt_version, _inactive(KNOB_PROMPTS, self.knobs))

    @property
    def identity_params(self) -> dict[str, object]:
        skip = _inactive(KNOB_PARAMS, self.knobs)
        return {k: v for k, v in self.params.model_dump().items() if k not in skip}

    @property
    def config_id(self) -> str:
        identity = {
            "provider": self.provider,
            "model": self.model,
            "prompt_version": self.prompt_version,
            "prompts_digest": self.prompts_digest,
            "knobs": self.knobs.model_dump(),
            "params": self.identity_params,
        }
        return sha256_hex(canonical_json(identity))[:12]

    @property
    def max_model_calls(self) -> int:
        """Worst-case model requests of one run (gateway 429 retries excluded)."""
        per_step = 1 + (self.params.max_retries if self.knobs.recovery == "retry" else 0)
        return self.params.max_steps * per_step

    def with_model(self, provider: str, model: str) -> HarnessConfig:
        return self.model_copy(update={"provider": provider, "model": model})


def load_config(path: str | Path) -> HarnessConfig:
    with open(path, "rb") as fh:
        return HarnessConfig.model_validate(tomllib.load(fh))
