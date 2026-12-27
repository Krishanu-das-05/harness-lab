import re
from pathlib import Path

from harnesslab.checking import CheckResult, changed_paths

EXPECTED = "0.27.2"


def check(workspace: Path, final_answer: str | None, fixture: Path) -> CheckResult:
    versions = set(re.findall(r"\d+\.\d+\.\d+", final_answer or ""))
    changed = changed_paths(fixture, workspace)
    sub = {"answer_is_0_27_2": (final_answer or "").strip() == EXPECTED,
           "no_files_modified": not changed}
    return CheckResult(all(sub.values()), sub,
                       {"versions_in_answer": sorted(versions), "changed": sorted(changed)})
