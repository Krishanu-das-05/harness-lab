"""Make tool output machine-independent so record/replay is deterministic across OSes."""

from __future__ import annotations

import os
import re
from pathlib import Path

MAX_RESULT_CHARS = 6000
_HEAD = 4000
_TAIL = 1500
_TIMING = re.compile(r"\bin \d+(?:\.\d+)?s\b")
_WIN_PATH = re.compile(r"(?<![\w\\])((?:[\w.-]+\\)+[\w.-]+)")


def _variants(path: Path) -> list[str]:
    s = str(path)
    out = {s, s.replace("\\", "/")}
    return sorted(out, key=len, reverse=True)


def normalize_output(text: str, work: Path, tmp: Path | None = None) -> str:
    text = text.replace("\r\n", "\n")
    flags = re.IGNORECASE if os.name == "nt" else 0
    for root, virtual in ((work, "/work"), (tmp, "/tmp")):
        if root is None:
            continue
        for variant in _variants(root.resolve()):
            text = re.sub(re.escape(variant), virtual, text, flags=flags)
    text = _WIN_PATH.sub(lambda m: m.group(1).replace("\\", "/"), text)
    text = text.replace("/work\\", "/work/").replace("/tmp\\", "/tmp/")
    return _TIMING.sub("in <t>s", text)


def truncate(text: str, limit: int = MAX_RESULT_CHARS) -> str:
    if len(text) <= limit:
        return text
    omitted = len(text) - _HEAD - _TAIL
    return f"{text[:_HEAD]}\n...[truncated {omitted} chars]...\n{text[-_TAIL:]}"
