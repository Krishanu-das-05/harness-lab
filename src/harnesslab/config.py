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


KNOB_PARAMS: dict[tuple[str, str], tuple[str, ...]] = {
    ("loop", "plan_execute"): ("max_plan_steps", "max_turns_per_plan_step"),
    ("permissions", "allowlist"): ("allowlist_tools",),
}
# Prompt files (by stem) that only some knob values use. Every other file is shared.
KNOB_PROMPTS: dict[tuple[str, str], tuple[str, ...]] = {
    ("loop", "single_pass"): ("single_pass",),
    ("loop", "plan_execute"): ("plan", "plan_step", "plan_done"),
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

    def with_model(self, provider: str, model: str) -> HarnessConfig:
        return self.model_copy(update={"provider": provider, "model": model})


def load_config(path: str | Path) -> HarnessConfig:
    with open(path, "rb") as fh:
        return HarnessConfig.model_validate(tomllib.load(fh))
