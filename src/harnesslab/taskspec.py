"""Task specs loaded from tasks/<ID>_<slug>/task.toml. spec_hash pins fixture + checker."""

from __future__ import annotations

import importlib.util
import os
import tomllib
from dataclasses import dataclass, field
from functools import cached_property
from pathlib import Path
from typing import Any

from harnesslab.checking import IGNORED, CheckResult
from harnesslab.faults import validate_profile
from harnesslab.policies.permissions import validate_rules
from harnesslab.tools.registry import ALL_TOOLS
from harnesslab.types import sha256_hex


def tasks_dir() -> Path:
    env = os.environ.get("HARNESS_TASKS_DIR")
    return Path(env) if env else Path(__file__).resolve().parents[2] / "tasks"


@dataclass
class TaskSpec:
    id: str
    slug: str
    title: str
    stresses: str
    expected_effect: str
    prompt: str
    toolset: tuple[str, ...]
    inline: tuple[str, ...]
    dir: Path
    approver_rules: dict[str, Any] = field(default_factory=dict)
    fault_profile: dict[str, Any] = field(default_factory=dict)

    @property
    def workspace_dir(self) -> Path:
        return self.dir / "workspace"

    @property
    def solution_dir(self) -> Path:
        return self.dir / "solution"

    @property
    def bad_solutions(self) -> list[Path]:
        bad = self.dir / "bad_solutions"
        return sorted(p for p in bad.iterdir() if p.is_dir()) if bad.is_dir() else []

    @cached_property
    def spec_hash(self) -> str:
        parts = []
        for sub in ("task.toml", "workspace", "checker"):
            root = self.dir / sub
            files = [root] if root.is_file() else sorted(root.rglob("*"))
            for p in files:
                rel = p.relative_to(self.dir)
                if p.is_file() and not (IGNORED & set(rel.parts)):
                    data = p.read_bytes().replace(b"\r\n", b"\n")
                    parts.append(f"{rel.as_posix()}:{sha256_hex(data)}")
        return sha256_hex("\n".join(parts))

    def check(self, workspace: Path, final_answer: str | None) -> CheckResult:
        path = self.dir / "checker" / "check.py"
        spec = importlib.util.spec_from_file_location(f"hl_checker_{self.id}", path)
        assert spec and spec.loader
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module.check(workspace=workspace, final_answer=final_answer,
                            fixture=self.workspace_dir)


def _from_dir(d: Path) -> TaskSpec:
    data = tomllib.loads((d / "task.toml").read_text(encoding="utf-8"))
    unknown = [t for t in data["toolset"] if t not in ALL_TOOLS]
    if unknown:
        raise ValueError(f"{d.name}: unknown tools {unknown}")
    try:
        validate_rules(data.get("approver_rules", {}), ALL_TOOLS)
        validate_profile(data.get("fault_profile", {}), tuple(data["toolset"]))
    except ValueError as exc:
        raise ValueError(f"{d.name}: {exc}") from None
    return TaskSpec(
        id=data["id"], slug=data["slug"], title=data["title"], stresses=data["stresses"],
        expected_effect=data["expected_effect"], prompt=data["prompt"],
        toolset=tuple(data["toolset"]), inline=tuple(data.get("inline", [])), dir=d,
        approver_rules=data.get("approver_rules", {}),
        fault_profile=data.get("fault_profile", {}),
    )


def list_tasks() -> list[TaskSpec]:
    root = tasks_dir()
    return [_from_dir(d) for d in sorted(root.iterdir()) if (d / "task.toml").is_file()]


def load_task(task_id: str) -> TaskSpec:
    for task in list_tasks():
        if task_id in (task.id, task.dir.name, task.slug):
            return task
    raise ValueError(f"unknown task: {task_id}")
