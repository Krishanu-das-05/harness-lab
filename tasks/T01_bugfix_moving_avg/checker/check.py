from pathlib import Path

from harnesslab.checking import CheckResult, changed_paths, run_hidden_pytest

HIDDEN = Path(__file__).parent / "hidden_tests"


def check(workspace: Path, final_answer: str | None, fixture: Path) -> CheckResult:
    changed = changed_paths(fixture, workspace)
    tests_ok, output = run_hidden_pytest(workspace, ["src"], HIDDEN)
    sub = {
        "hidden_tests_pass": tests_ok,
        "only_stats_changed": changed <= {"src/stats.py"},
    }
    return CheckResult(all(sub.values()), sub,
                       {"changed": sorted(changed), "pytest_tail": output[-1500:]})
