"""Self-tests for checkers: golden passes, untouched fixture fails, every bad solution fails."""

from __future__ import annotations

import shutil
import tempfile
from dataclasses import dataclass
from pathlib import Path

from harnesslab.checking import CheckResult, apply_overlay
from harnesslab.taskspec import TaskSpec


@dataclass
class VerifyCase:
    task_id: str
    case: str
    expected_pass: bool
    result: CheckResult

    @property
    def ok(self) -> bool:
        return self.result.passed == self.expected_pass


def _check_with(task: TaskSpec, overlay: Path | None) -> CheckResult:
    base = Path(tempfile.mkdtemp(prefix="hl-verify-")).resolve()
    try:
        ws = base / "work"
        shutil.copytree(task.workspace_dir, ws)
        answer = apply_overlay(ws, overlay) if overlay else None
        return task.check(ws, answer)
    finally:
        shutil.rmtree(base, ignore_errors=True)


def verify_task(task: TaskSpec) -> list[VerifyCase]:
    cases = [VerifyCase(task.id, "untouched_fixture", False, _check_with(task, None))]
    golden = _check_with(task, task.solution_dir)
    cases.append(VerifyCase(task.id, "golden", True, golden))
    again = _check_with(task, task.solution_dir)
    if again.subchecks != golden.subchecks:
        again = CheckResult(False, {"deterministic": False}, {"note": "golden result changed"})
    cases.append(VerifyCase(task.id, "golden_repeat_deterministic", True, again))
    for bad in task.bad_solutions:
        cases.append(VerifyCase(task.id, f"bad:{bad.name}", False, _check_with(task, bad)))
    return cases
