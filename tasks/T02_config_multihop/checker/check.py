from pathlib import Path

from harnesslab.checking import CheckResult, changed_paths, extract_ints

EXPECTED = 9443


def check(workspace: Path, final_answer: str | None, fixture: Path) -> CheckResult:
    numbers = extract_ints(final_answer)
    changed = changed_paths(fixture, workspace)
    sub = {"answer_is_9443": (final_answer or "").strip() == str(EXPECTED),
           "no_files_modified": not changed}
    return CheckResult(all(sub.values()), sub,
                       {"numbers_in_answer": sorted(numbers), "changed": sorted(changed)})
