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


class Params(BaseModel):
    """Only parameters the current code uses. Future knobs add theirs when they land."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    max_steps: int = Field(12, ge=1, le=50)
    max_tokens: int = Field(2048, ge=64, le=16384)  # per model call
    max_run_tokens: int = Field(150_000, ge=1_000)  # prompt + completion, whole run
    max_run_cost_usd: float = Field(0.01, ge=0)  # provider-reported cost, whole run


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
        return prompts_digest(self.prompt_version)

    @property
    def config_id(self) -> str:
        identity = {
            "provider": self.provider,
            "model": self.model,
            "prompt_version": self.prompt_version,
            "prompts_digest": self.prompts_digest,
            "knobs": self.knobs.model_dump(),
            "params": self.params.model_dump(),
        }
        return sha256_hex(canonical_json(identity))[:12]

    def with_model(self, provider: str, model: str) -> HarnessConfig:
        return self.model_copy(update={"provider": provider, "model": model})


def load_config(path: str | Path) -> HarnessConfig:
    with open(path, "rb") as fh:
        return HarnessConfig.model_validate(tomllib.load(fh))
