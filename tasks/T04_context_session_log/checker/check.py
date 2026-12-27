import re
from pathlib import Path

from harnesslab.checking import CheckResult, changed_paths

EXPECTED = "u-90210"


def check(workspace: Path, final_answer: str | None, fixture: Path) -> CheckResult:
    users = set(re.findall(r"u-\d{5}", final_answer or ""))
    changed = changed_paths(fixture, workspace)
    sub = {"answer_is_user": (final_answer or "").strip() == EXPECTED,
           "no_files_modified": not changed}
    return CheckResult(all(sub.values()), sub,
                       {"users_in_answer": sorted(users), "changed": sorted(changed)})
