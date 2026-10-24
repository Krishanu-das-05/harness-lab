"""Secret scanner for the working tree, the staged diff and git history.

Findings report only a location and a pattern name, never the matched text.
"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

PATTERNS = {
    "openrouter_key": re.compile(r"sk-or-v1-[A-Za-z0-9]{16,}"),
    "groq_key": re.compile(r"gsk_[A-Za-z0-9]{16,}"),
    "bearer_token": re.compile(r"Bearer\s+[A-Za-z0-9._~+/-]{20,}"),
}

Finding = tuple[str, str]  # (location, pattern name)


def scan_text(text: str) -> list[str]:
    return [name for name, pattern in PATTERNS.items() if pattern.search(text)]


def _git(*args: str) -> str:
    out = subprocess.run(["git", *args], capture_output=True, text=True, encoding="utf-8",
                         errors="replace")
    return out.stdout if out.returncode == 0 else ""


def _is_env_file(path: str) -> bool:
    name = Path(path).name
    return name == ".env" or (name.startswith(".env.") and name != ".env.example")


def scan_worktree() -> list[Finding]:
    """Every file git would track (committed, staged or untracked but not ignored)."""
    findings: list[Finding] = []
    for path in _git("ls-files", "--cached", "--others", "--exclude-standard").splitlines():
        if _is_env_file(path):
            findings.append((path, "env_file_not_ignored"))
            continue
        try:
            lines = Path(path).read_text(encoding="utf-8", errors="ignore").splitlines()
        except OSError:
            continue
        findings += [(f"{path}:{n}", name) for n, line in enumerate(lines, 1)
                     for name in scan_text(line)]
    return findings


def scan_diff(diff: str, label: str) -> list[Finding]:
    """Scan added lines of a unified diff (`git diff` or `git log -p`)."""
    findings: list[Finding] = []
    commit, path = "", "?"
    for line in diff.splitlines():
        if line.startswith("commit "):
            commit = line.split()[1][:10] + ":"
        elif line.startswith("+++ "):
            path = line[6:] if line.startswith("+++ b/") else line[4:]
            if _is_env_file(path):
                findings.append((f"{label}:{commit}{path}", "env_file_committed"))
        elif line.startswith("+"):
            findings += [(f"{label}:{commit}{path}", name) for name in scan_text(line)]
    return findings


def scan_staged() -> list[Finding]:
    return scan_diff(_git("diff", "--cached", "-U0"), "staged")


def scan_history() -> list[Finding]:
    return scan_diff(_git("log", "-p", "--all", "-U0", "--format=commit %H"), "history")
