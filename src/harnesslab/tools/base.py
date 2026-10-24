"""Tool specs: an OpenAI function schema plus a category the permission policies key off."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Literal

from harnesslab.tools.sandbox import Sandbox

Category = Literal["read", "mutate", "execute", "control"]
ToolFn = Callable[[Sandbox, dict[str, Any], float], str]


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    parameters: dict[str, Any]
    category: Category
    fn: ToolFn

    def schema(self) -> dict[str, Any]:
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": self.parameters,
            },
        }


def obj(properties: dict[str, Any], required: list[str] | None = None) -> dict[str, Any]:
    return {
        "type": "object",
        "properties": properties,
        "required": required or [],
        "additionalProperties": False,
    }


def check_args(spec: ToolSpec, args: dict[str, Any]) -> str | None:
    """Minimal schema check: required keys present, no unknown keys, primitive types match."""
    props = spec.parameters.get("properties", {})
    missing = [k for k in spec.parameters.get("required", []) if k not in args]
    if missing:
        return f"missing required argument(s): {', '.join(missing)}"
    unknown = [k for k in args if k not in props]
    if unknown:
        return f"unknown argument(s): {', '.join(sorted(unknown))}"
    types = {"string": str, "integer": int, "array": list, "boolean": bool}
    for key, value in args.items():
        expected = types.get(props[key].get("type"))
        if expected is int and isinstance(value, bool):
            return f"argument {key!r} must be an integer"
        if expected and not isinstance(value, expected):
            return f"argument {key!r} must be of type {props[key]['type']}"
    return None
