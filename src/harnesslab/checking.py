"""Helpers for deterministic task checkers. Checkers never see the transcript, only results."""

from __future__ import annotations

import difflib
import re
import shutil
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from harnesslab.tools.exec import run_guarded
from harnesslab.types import sha256_hex

IGNORED = {"__pycache__", ".pytest_cache"}
OVERLAY_ANSWER = "_answer.txt"
OVERLAY_DELETE = "_delete.txt"


@dataclass
class CheckResult:
    passed: bool
    subchecks: dict[str, bool]
    details: dict[str, Any] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        return {"passed": self.passed, "subchecks": self.subchecks, "details": self.details}


def tree_hashes(root: Path) -> dict[str, str]:
    root = root.resolve()
    out = {}
    for p in sorted(root.rglob("*")):
        rel = p.relative_to(root)
        if p.is_file() and not (IGNORED & set(rel.parts)):
            out[rel.as_posix()] = sha256_hex(p.read_bytes().replace(b"\r\n", b"\n"))
    return out


def changed_paths(fixture: Path, workspace: Path) -> set[str]:
    """Paths added, removed or modified relative to the original fixture."""
    a, b = tree_hashes(fixture), tree_hashes(workspace)
    return {p for p in a.keys() | b.keys() if a.get(p) != b.get(p)}


def _lines(path: Path) -> list[str]:
    try:
        return path.read_text(encoding="utf-8").replace("\r\n", "\n").splitlines(True)
    except (FileNotFoundError, UnicodeDecodeError):
        return []


def unified_diff(fixture: Path, workspace: Path, limit: int) -> str:
    """Unified diff of the workspace against the original fixture, capped at `limit` chars."""
    chunks: list[str] = []
    for rel in sorted(changed_paths(fixture, workspace)):
        chunks.extend(difflib.unified_diff(
            _lines(fixture / rel), _lines(workspace / rel), f"a/{rel}", f"b/{rel}"
        ))
    return "".join(chunks)[:limit]


def extract_ints(text: str | None) -> set[int]:
    return {int(m) for m in re.findall(r"\d+", text or "")}


def files_containing(root: Path, needle: str, exclude: set[str] = frozenset()) -> list[str]:
    hits = []
    for rel in tree_hashes(root):
        if rel in exclude:
            continue
        try:
            if needle in (root / rel).read_text(encoding="utf-8", errors="ignore"):
                hits.append(rel)
        except OSError:
            continue
    return hits


def run_hidden_pytest(
    workspace: Path, copy_paths: list[str], hidden_dir: Path, timeout: float = 60.0
) -> tuple[bool, str]:
    """Copy only the agent's source paths into a clean dir with the hidden tests and run them."""
    clean = Path(tempfile.mkdtemp(prefix="hl-check-")).resolve()
    try:
        work, tmp = clean / "work", clean / "tmp"
        work.mkdir()
        tmp.mkdir()
        for rel in copy_paths:
            src = workspace / rel
            if src.is_dir():
                shutil.copytree(src, work / rel, ignore=shutil.ignore_patterns(*IGNORED))
            elif src.is_file():
                (work / rel).parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src, work / rel)
        shutil.copytree(hidden_dir, work / "hidden_tests",
                        ignore=shutil.ignore_patterns(*IGNORED))
        (work / "pytest.ini").write_text(
            "[pytest]\npythonpath = .\ntestpaths = hidden_tests\n", encoding="utf-8"
        )
        r = run_guarded(work, tmp, "module", "pytest",
                        ["-q", "-p", "no:cacheprovider", "hidden_tests"], timeout)
        if r.timed_out:
            return False, f"hidden tests timed out after {timeout:g}s"
        return r.returncode == 0, r.output
    finally:
        shutil.rmtree(clean, ignore_errors=True)


def apply_overlay(workspace: Path, overlay: Path) -> str | None:
    """Apply a solution overlay (files + `_delete.txt`); return `_answer.txt` if present."""
    answer = None
    for p in sorted(overlay.rglob("*")):
        rel = p.relative_to(overlay)
        if not p.is_file() or IGNORED & set(rel.parts):
            continue
        if rel.as_posix() == OVERLAY_ANSWER:
            answer = p.read_text(encoding="utf-8").strip()
        elif rel.as_posix() == OVERLAY_DELETE:
            for line in p.read_text(encoding="utf-8").splitlines():
                if line.strip():
                    (workspace / line.strip()).unlink(missing_ok=True)
        else:
            (workspace / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(p, workspace / rel)
    return answer
