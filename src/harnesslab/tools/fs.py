"""File tools, all confined to the sandbox workspace."""

from __future__ import annotations

import fnmatch
import re
from typing import Any

from harnesslab.errors import ToolError
from harnesslab.tools.base import ToolSpec, obj
from harnesslab.tools.sandbox import IGNORED_NAMES, Sandbox

MAX_READ_LINES = 200
MAX_READ_BYTES = 5500  # below normalize.MAX_RESULT_CHARS, so a read is never cut in the middle
MAX_WRITE_BYTES = 100 * 1024
MAX_SEARCH_FILE_BYTES = 200 * 1024
MAX_SEARCH_MATCHES = 20


def _read_text(sb: Sandbox, path: str) -> tuple[Any, str]:
    p = sb.resolve(path)
    if not p.is_file():
        raise ToolError(f"no such file: {path}")
    try:
        return p, p.read_text(encoding="utf-8").replace("\r\n", "\n")
    except UnicodeDecodeError:
        raise ToolError("file is not UTF-8 text") from None


def list_dir(sb: Sandbox, args: dict[str, Any], _timeout: float) -> str:
    root = sb.resolve(args.get("path", "."))
    if not root.is_dir():
        raise ToolError(f"not a directory: {args.get('path', '.')}")
    depth = max(1, min(int(args.get("depth", 2)), 2))
    lines: list[str] = []

    def walk(d: Any, level: int) -> None:
        for child in sorted(d.iterdir(), key=lambda c: c.name):
            if child.name in IGNORED_NAMES:
                continue
            rel = sb.rel(child)
            lines.append(rel + "/" if child.is_dir() else rel)
            if child.is_dir() and level < depth:
                walk(child, level + 1)

    walk(root, 1)
    return "\n".join(lines) if lines else "(empty directory)"


def read_file(sb: Sandbox, args: dict[str, Any], _timeout: float) -> str:
    p, text = _read_text(sb, args["path"])
    lines = text.split("\n")
    if lines and lines[-1] == "":
        lines.pop()
    if not lines:
        return f"{sb.display(p)} (empty file)"
    start = max(int(args.get("start_line", 1)), 1)
    if start > len(lines):
        raise ToolError(f"start_line {start} is past the end of the file ({len(lines)} lines)")
    end = min(int(args.get("end_line", start + MAX_READ_LINES - 1)), len(lines),
              start + MAX_READ_LINES - 1)
    out, size = [], 0
    for n in range(start, end + 1):
        line = f"{n:>5}| {lines[n - 1]}"
        size += len(line) + 1
        if size > MAX_READ_BYTES:
            end = n - 1
            break
        out.append(line)
    header = f"{sb.display(p)} (lines {start}-{end} of {len(lines)})"
    if end < len(lines):
        header += f"; use start_line={end + 1} to continue"
    return header + "\n" + "\n".join(out)


def search(sb: Sandbox, args: dict[str, Any], _timeout: float) -> str:
    try:
        pattern = re.compile(args["pattern"])
    except re.error as exc:
        raise ToolError(f"invalid regex: {exc}") from None
    glob = args.get("glob")
    matches: list[str] = []
    total = 0
    for rel in sb.files():
        if glob and not fnmatch.fnmatch(rel, glob):
            continue
        p = sb.work / rel
        if p.stat().st_size > MAX_SEARCH_FILE_BYTES:
            continue
        try:
            text = p.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        for n, line in enumerate(text.splitlines(), 1):
            if pattern.search(line):
                total += 1
                if len(matches) < MAX_SEARCH_MATCHES:
                    matches.append(f"{rel}:{n}: {line.strip()[:200]}")
    if not matches:
        return "no matches"
    more = total - len(matches)
    return "\n".join(matches) + (f"\n({more} more matches not shown)" if more else "")


def write_file(sb: Sandbox, args: dict[str, Any], _timeout: float) -> str:
    p = sb.resolve(args["path"])
    content = args["content"]
    if len(content.encode("utf-8")) > MAX_WRITE_BYTES:
        raise ToolError(f"content too large (max {MAX_WRITE_BYTES} bytes)")
    if p.is_dir():
        raise ToolError("path is a directory")
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(content, encoding="utf-8", newline="\n")
    return f"wrote {len(content)} chars to {sb.display(p)}"


def edit_file(sb: Sandbox, args: dict[str, Any], _timeout: float) -> str:
    p, text = _read_text(sb, args["path"])
    old, new = args["old"], args["new"]
    if not old:
        raise ToolError("'old' must not be empty")
    count = text.count(old)
    if count != 1:
        raise ToolError(f"'old' must match exactly once, found {count} matches")
    p.write_text(text.replace(old, new, 1), encoding="utf-8", newline="\n")
    return f"edited {sb.display(p)}"


def delete_file(sb: Sandbox, args: dict[str, Any], _timeout: float) -> str:
    p = sb.resolve(args["path"])
    if not p.is_file():
        raise ToolError(f"no such file: {args['path']}")
    p.unlink()
    return f"deleted {sb.display(p)}"


def finish(_sb: Sandbox, _args: dict[str, Any], _timeout: float) -> str:
    return "finished"


_PATH = {"type": "string", "description": "Path relative to /work"}

FS_TOOLS = [
    ToolSpec("list_dir", "List files and directories (sorted, up to depth 2).",
             obj({"path": _PATH, "depth": {"type": "integer", "minimum": 1, "maximum": 2}}),
             "read", list_dir),
    ToolSpec("read_file", f"Read a text file with line numbers (max {MAX_READ_LINES} lines).",
             obj({"path": _PATH, "start_line": {"type": "integer", "minimum": 1},
                  "end_line": {"type": "integer", "minimum": 1}}, ["path"]),
             "read", read_file),
    ToolSpec("search", f"Regex search over file contents (max {MAX_SEARCH_MATCHES} matches).",
             obj({"pattern": {"type": "string"},
                  "glob": {"type": "string", "description": "Optional glob, e.g. src/*.py"}},
                 ["pattern"]),
             "read", search),
    ToolSpec("write_file", "Create or overwrite a text file.",
             obj({"path": _PATH, "content": {"type": "string"}}, ["path", "content"]),
             "mutate", write_file),
    ToolSpec("edit_file", "Replace one exact occurrence of `old` with `new` in a file.",
             obj({"path": _PATH, "old": {"type": "string"}, "new": {"type": "string"}},
                 ["path", "old", "new"]),
             "mutate", edit_file),
    ToolSpec("delete_file", "Delete a single file.", obj({"path": _PATH}, ["path"]),
             "mutate", delete_file),
    ToolSpec("finish", "Finish the task with a short final answer.",
             obj({"answer": {"type": "string"}}, ["answer"]), "control", finish),
]
