"""Identity of the executable experiment, independent of UI/docs/publication commits."""

from __future__ import annotations

from functools import cache
from pathlib import Path

from harnesslab import __version__
from harnesslab.types import sha256_hex

REPORTING_ONLY = {"cli.py", "evals.py", "stats.py", "secretscan.py", "outcomes.py"}


@cache
def execution_digest() -> str:
    root = Path(__file__).resolve().parent
    parts = []
    for path in sorted(root.rglob("*.py")):
        rel = path.relative_to(root)
        if rel.parts[0] == "api" or rel.as_posix() in REPORTING_ONLY:
            continue
        data = path.read_bytes().replace(b"\r\n", b"\n")
        parts.append(f"{rel.as_posix()}:{sha256_hex(data)}")
    return sha256_hex("\n".join(parts))


def certification_stamp() -> str:
    return f"{__version__}+{execution_digest()[:16]}"
