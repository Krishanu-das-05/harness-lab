"""Deterministic fault injection from a task's [fault_profile] (same faults for every config).

```toml
[fault_profile]
model_errors = [{ call = 2 }, { call = 3 }]      # 1-based model-call attempts that fail
tool_errors = [{ tool = "run_tests", call = 1 }]  # 1-based calls of that tool that time out
```

Model faults wrap the backend in record/scripted mode only: in replay the recorded injected
error is re-raised by the replayer, so the same path runs without injecting twice. Tool
faults are re-applied on replay (tools re-run), which keeps the event signature identical.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Mapping
from typing import Any

from harnesslab.errors import ModelCallError, ToolTimeout
from harnesslab.model import ModelBackend
from harnesslab.types import ModelRequest, ModelResponse


def validate_profile(profile: Mapping[str, Any], tool_names: tuple[str, ...] | None = None) -> None:
    if not isinstance(profile, Mapping):
        raise ValueError("fault_profile must be a table")
    for key, entries in profile.items():
        allowed = {"model_errors": {"call"}, "tool_errors": {"tool", "call"}}.get(key)
        if allowed is None:
            raise ValueError(f"fault_profile: unknown key {key!r}")
        if not isinstance(entries, list):
            raise ValueError(f"fault_profile.{key} must be a list")
        seen = set()
        for e in entries:
            if (not isinstance(e, Mapping) or set(e) != allowed
                    or type(e["call"]) is not int or e["call"] < 1):
                raise ValueError(f"fault_profile.{key}: invalid entry {e!r}")
            if key == "tool_errors" and (
                not isinstance(e["tool"], str)
                or (tool_names is not None and e["tool"] not in tool_names)
            ):
                raise ValueError(f"fault_profile.{key}: unknown tool")
            identity = (e.get("tool"), e["call"])
            if identity in seen:
                raise ValueError(f"fault_profile.{key}: duplicate entry")
            seen.add(identity)


class FaultyBackend:
    def __init__(self, backend: ModelBackend, profile: Mapping[str, Any]) -> None:
        self.backend = backend
        self.fail = {e["call"] for e in profile.get("model_errors", [])}
        self.attempts = 0

    def send(self, req: ModelRequest) -> ModelResponse:
        self.attempts += 1
        if self.attempts in self.fail:
            raise ModelCallError("injected", "injected fault: model call timed out")
        return self.backend.send(req)


class ToolFaults:
    def __init__(self, profile: Mapping[str, Any]) -> None:
        self.fail = {(e["tool"], e["call"]) for e in profile.get("tool_errors", [])}
        self.calls: Counter[str] = Counter()

    def check(self, tool: str) -> None:
        """Count this tool call; raise ToolTimeout if the profile says it fails."""
        self.calls[tool] += 1
        if (tool, self.calls[tool]) in self.fail:
            raise ToolTimeout(f"injected fault: {tool} timed out")
