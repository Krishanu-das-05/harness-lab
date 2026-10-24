"""Per-run temp workspace shown to the model as /work.

This is path confinement for the file tools, NOT an isolation boundary (see ADR-008).
"""

from __future__ import annotations

import re
import shutil
import tempfile
from pathlib import Path

from harnesslab.errors import ToolError

VIRTUAL_ROOT = "/work"
IGNORED_NAMES = {"__pycache__", ".pytest_cache"}
_RESERVED = {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)),
             *(f"LPT{i}" for i in range(1, 10))}
_DRIVE = re.compile(r"^[A-Za-z]:")


def _ignore(_dir: str, names: list[str]) -> set[str]:
    return {n for n in names if n in IGNORED_NAMES}


class Sandbox:
    def __init__(self, base: Path) -> None:
        self.base = base
        self.work = base / "work"
        self.tmp = base / "tmp"

    @classmethod
    def create(cls, fixture: Path) -> Sandbox:
        base = Path(tempfile.mkdtemp(prefix="hl-")).resolve()
        shutil.copytree(fixture, base / "work", ignore=_ignore)
        (base / "tmp").mkdir()
        return cls(base)

    def cleanup(self) -> None:
        shutil.rmtree(self.base, ignore_errors=True)

    def resolve(self, user_path: str | None) -> Path:
        """Map a model-supplied path to a real path inside the workspace, or raise ToolError."""
        if user_path is None:
            user_path = "."
        if not isinstance(user_path, str):
            raise ToolError("path must be a string")
        p = user_path.strip().replace("\\", "/")
        if p == VIRTUAL_ROOT or p.startswith(VIRTUAL_ROOT + "/"):
            p = p[len(VIRTUAL_ROOT):].lstrip("/") or "."
        if not p:
            p = "."
        if p.startswith("/") or _DRIVE.match(p):
            raise ToolError("absolute paths are not allowed; use paths relative to /work")
        if ":" in p or "\x00" in p:
            raise ToolError("invalid characters in path")
        parts = [x for x in p.split("/") if x not in ("", ".")]
        for part in parts:
            if part == "..":
                raise ToolError("'..' is not allowed in paths")
            if part.split(".")[0].upper() in _RESERVED or part.endswith((" ", ".")):
                raise ToolError(f"invalid path component: {part!r}")
        root = self.work.resolve()
        target = root.joinpath(*parts).resolve()
        if not target.is_relative_to(root):
            raise ToolError("path escapes the workspace")
        return target

    def rel(self, path: Path) -> str:
        rel = path.resolve().relative_to(self.work.resolve()).as_posix()
        return "" if rel == "." else rel

    def display(self, path: Path) -> str:
        rel = self.rel(path)
        return f"{VIRTUAL_ROOT}/{rel}" if rel else VIRTUAL_ROOT

    def files(self) -> list[str]:
        root = self.work.resolve()
        return sorted(
            p.relative_to(root).as_posix()
            for p in root.rglob("*")
            if p.is_file() and not (IGNORED_NAMES & set(p.relative_to(root).parts))
        )

    def tree(self) -> str:
        files = self.files()
        return "\n".join(files) if files else "(empty)"
