"""RunContext: the single mediator between loops and the model/tools. Keeps knobs orthogonal."""

from __future__ import annotations

from typing import Any

from harnesslab.checking import unified_diff
from harnesslab.config import HarnessConfig
from harnesslab.errors import BudgetExceeded
from harnesslab.faults import ToolFaults
from harnesslab.model.gateway import ModelGateway
from harnesslab.model.providers import ProviderConfig
from harnesslab.policies.tokens import estimate_tokens
from harnesslab.promptlib import load_prompts, render
from harnesslab.registry import Policies
from harnesslab.runlog.logger import RunLogger
from harnesslab.state import RunState
from harnesslab.taskspec import TaskSpec
from harnesslab.tools.executor import execute_tool, record_not_executed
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
    ) -> None:
        self.config = config
        self.task = task
        self.sandbox = sandbox
        self.logger = logger
        self.gateway = gateway
        self.policies = policies
        self.provider = provider
        self.seed = seed
        self.tool_faults = ToolFaults(task.fault_profile)
        self.state = RunState(messages=self.initial_messages())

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

    def prompt(self, name: str, **values: str) -> str:
        """A rendered prompt file of this config's prompt version (loops add these as turns)."""
        return render(self.config.prompt_version, name, **values).strip()

    def tool_schemas(self) -> list[dict[str, Any]]:
        return [ALL_TOOLS[name].schema() for name in self.task.toolset]

    def prepare_messages(self, messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Input messages for the next model call, shaped by the context strategy."""
        return self.policies.context.prepare(messages, self)

    def workspace_diff(self, limit: int) -> str:
        return unified_diff(self.task.workspace_dir, self.sandbox.work, limit)

    def chat(self, *, purpose: Purpose, tools: list[dict[str, Any]] | None = None) -> ModelResponse:
        return self.complete(self.prepare_messages(self.state.messages), purpose=purpose,
                             tools=tools)

    def complete(
        self,
        messages: list[dict[str, Any]],
        *,
        purpose: Purpose,
        tools: list[dict[str, Any]] | None = None,
        max_tokens: int | None = None,
    ) -> ModelResponse:
        """One model call (with the recovery policy) on exactly these messages; usage is
        added to the run's token and cost totals."""
        if over := self.state.budget_stop(
            self.config.params.max_run_tokens, self.config.params.max_run_cost_usd
        ):
            raise BudgetExceeded(over.value)
        req = ModelRequest(
            model=self.config.model, messages=messages, tools=tools,
            temperature=0.0, max_tokens=max_tokens or self.config.params.max_tokens,
            seed=self.seed, extra=dict(self.provider.extra_body),
        )
        resp = self.policies.recovery.call_model(lambda: self.gateway.call(req, purpose), self)
        usage = resp.usage
        # A provider that omits usage must not make the token cap silently ineffective.
        self.state.prompt_tokens += usage.prompt_tokens or estimate_tokens(messages, tools)
        self.state.completion_tokens += usage.completion_tokens
        self.state.cost_usd += usage.cost_usd
        return resp

    def act(self, call: ToolCall) -> ToolResult:
        return execute_tool(call, self)

    def skip(self, call: ToolCall, reason: str) -> ToolResult:
        return record_not_executed(call, reason, self)
