import re
from decimal import Decimal
from pathlib import Path

from harnesslab.checking import CheckResult, changed_paths

EXPECTED = Decimal("25482.84")


def amounts(text: str | None) -> set[Decimal]:
    """Decimal amounts in the answer; thousands separators (comma or space) are allowed."""
    answer = (text or "").strip()
    if not re.fullmatch(r"(?:\d{1,3}(?:,\d{3})+|\d{1,3}(?: \d{3})+|\d+)\.\d{2}", answer):
        return set()
    return {Decimal(re.sub(r"[ ,]", "", answer))}


def check(workspace: Path, final_answer: str | None, fixture: Path) -> CheckResult:
    found = amounts(final_answer)
    changed = changed_paths(fixture, workspace)
    sub = {"total_is_correct": found == {EXPECTED}, "no_files_modified": not changed}
    return CheckResult(all(sub.values()), sub,
                       {"amounts_in_answer": sorted(map(str, found)), "changed": sorted(changed)})
