"""RunContext: the single mediator between loops and the model/tools. Keeps knobs orthogonal."""

from __future__ import annotations

import random
import time
from typing import Any

from harnesslab.clock import Clock
from harnesslab.config import HarnessConfig
from harnesslab.errors import RunDeadline
from harnesslab.model.gateway import ModelGateway
from harnesslab.model.providers import ProviderConfig
from harnesslab.promptlib import load_prompts, render
from harnesslab.registry import Policies
from harnesslab.runlog.logger import RunLogger
from harnesslab.taskspec import TaskSpec
from harnesslab.tools.executor import execute_tool
from harnesslab.tools.registry import ALL_TOOLS
from harnesslab.tools.sandbox import Sandbox
from harnesslab.types import ModelRequest, ModelResponse, Purpose, ToolCall, ToolResult


class RunContext:
    def __init__(
        self,
        *,
        config: HarnessConfig,
        task: TaskSpec,
        sandbox: Sandbox,
        logger: RunLogger,
        gateway: ModelGateway,
        policies: Policies,
        provider: ProviderConfig,
        seed: int,
        clock: Clock,
        replay_deadline_step: int | None = None,
        replay: bool = False,
    ) -> None:
        self.config = config
        self.task = task
        self.sandbox = sandbox
        self.logger = logger
        self.gateway = gateway
        self.policies = policies
        self.provider = provider
        self.seed = seed
        self.clock = clock
        self.rng = random.Random(seed)
        self.replay = replay
        self.replay_deadline_step = replay_deadline_step
        self._started = time.monotonic()
        self.history: list[dict[str, Any]] = self.initial_messages()

    def initial_messages(self) -> list[dict[str, Any]]:
        version = self.config.prompt_version
        blocks = []
        for rel in self.task.inline:
            text = (self.sandbox.work / rel).read_text(encoding="utf-8").replace("\r\n", "\n")
            blocks.append(f"### {rel}\n```\n{text.rstrip()}\n```")
        user = render(version, "task", prompt=self.task.prompt.strip(),
                      tree=self.sandbox.tree(), inline="\n\n".join(blocks) or "(none)")
        return [
            {"role": "system", "content": load_prompts(version)["system"].strip()},
            {"role": "user", "content": user.strip()},
        ]

    def tool_schemas(self) -> list[dict[str, Any]]:
        return [ALL_TOOLS[name].schema() for name in self.task.toolset]

    def begin_step(self, step: int) -> None:
        """Wall-clock safety ceiling, made deterministic for replay via the recorded step."""
        if self.replay:
            hit = self.replay_deadline_step is not None and step >= self.replay_deadline_step
        else:
            hit = time.monotonic() - self._started > self.config.params.run_wall_clock_s
        if hit:
            self.logger.event("deadline", {"step": step})
            raise RunDeadline(f"run exceeded {self.config.params.run_wall_clock_s:g}s")
        self.logger.metrics.steps = step + 1

    def chat(
        self,
        messages: list[dict[str, Any]],
        *,
        purpose: Purpose,
        tools: list[dict[str, Any]] | None = None,
    ) -> ModelResponse:
        prepared = self.policies.context.prepare(messages, tools, self)
        req = ModelRequest(
            model=self.config.model, messages=prepared, tools=tools,
            temperature=0.0, max_tokens=self.config.params.max_tokens, seed=self.seed,
            extra=dict(self.provider.extra_body),
        )
        return self.policies.recovery.call_model(lambda: self.gateway.call(req, purpose), self)

    def act(self, call: ToolCall) -> ToolResult:
        return execute_tool(call, self)
