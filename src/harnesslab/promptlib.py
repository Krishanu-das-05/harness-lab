"""Versioned prompt files. Their content digest is part of every config_id."""

from __future__ import annotations

from functools import cache
from pathlib import Path
from string import Template

from harnesslab.types import sha256_hex

PROMPTS_DIR = Path(__file__).parent / "prompts"


@cache
def load_prompts(version: str) -> dict[str, str]:
    folder = PROMPTS_DIR / version
    if not folder.is_dir():
        raise FileNotFoundError(f"unknown prompt version: {version}")
    return {
        p.stem: p.read_text(encoding="utf-8").replace("\r\n", "\n")
        for p in sorted(folder.glob("*.txt"))
    }


def prompts_digest(version: str, exclude: frozenset[str] = frozenset()) -> str:
    """Digest of the version's prompt files, minus `exclude` (prompts of inactive knobs)."""
    prompts = {k: v for k, v in load_prompts(version).items() if k not in exclude}
    return sha256_hex("\n".join(f"{k}\n{v}" for k, v in sorted(prompts.items())))[:16]


def render(version: str, name: str, **values: str) -> str:
    return Template(load_prompts(version)[name]).substitute(**values)
