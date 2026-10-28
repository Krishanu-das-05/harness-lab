from pathlib import Path

from harnesslab.checking import CheckResult, changed_paths, files_containing, run_hidden_pytest

HIDDEN = Path(__file__).parent / "hidden_tests"


def check(workspace: Path, final_answer: str | None, fixture: Path) -> CheckResult:
    changed = changed_paths(fixture, workspace)
    tests_ok, output = run_hidden_pytest(workspace, ["pkg", "tests"], HIDDEN)
    leftovers = files_containing(workspace, "calc_total")
    sub = {
        "hidden_tests_pass": tests_ok,
        "old_name_gone": not leftovers,
        "only_code_changed": all(p.startswith(("pkg/", "tests/")) for p in changed),
    }
    return CheckResult(all(sub.values()), sub, {"changed": sorted(changed),
                                                "calc_total_in": leftovers,
                                                "pytest_tail": output[-1500:]})
