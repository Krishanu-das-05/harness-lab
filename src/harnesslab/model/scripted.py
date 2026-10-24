"""Deterministic offline backend: returns pre-written raw responses in order.

Responses are raw OpenAI-format dicts parsed by the same parser as live traffic, so a
scripted run exercises exactly the same code path (and records the same shapes).
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import Any

from harnesslab.errors import ModelCallError
from harnesslab.model.parsing import parse_chat_response
from harnesslab.types import ModelRequest, ModelResponse, canonical_json

Step = dict[str, Any] | ModelCallError | Callable[[ModelRequest], "dict[str, Any] | ModelCallError"]


def reply(
    content: str | None = None,
    calls: Sequence[tuple[str, dict[str, Any] | str]] = (),
    *,
    turn: int = 0,
    model: str = "scripted/oracle",
    prompt_tokens: int = 0,
    completion_tokens: int = 0,
    cost: float = 0.0,
) -> dict[str, Any]:
    """Build a raw chat-completion body. A call's args may be a raw string (to test bad JSON)."""
    tool_calls = [
        {
            "id": f"call_{turn}_{i}",
            "type": "function",
            "function": {
                "name": name,
                "arguments": args if isinstance(args, str) else canonical_json(args),
            },
        }
        for i, (name, args) in enumerate(calls)
    ]
    message: dict[str, Any] = {"role": "assistant", "content": content}
    if tool_calls:
        message["tool_calls"] = tool_calls
    return {
        "id": f"scripted-{turn}",
        "model": model,
        "provider": "scripted",
        "choices": [
            {"index": 0, "message": message, "finish_reason": "tool_calls" if calls else "stop"}
        ],
        "usage": {"prompt_tokens": prompt_tokens, "completion_tokens": completion_tokens,
                  "cost": cost},
    }


def script(*turns: Step) -> list[Step]:
    """Number the turns so tool-call ids are unique and stable."""
    out: list[Step] = []
    for i, turn in enumerate(turns):
        if isinstance(turn, dict) and turn.get("id", "").startswith("scripted-"):
            turn = dict(turn, id=f"scripted-{i}")
            msg = turn["choices"][0]["message"]
            for j, tc in enumerate(msg.get("tool_calls") or []):
                tc["id"] = f"call_{i}_{j}"
        out.append(turn)
    return out


class StatelessScript:
    """Picks the step from the number of assistant turns already in the request.

    Unlike ScriptedModel it can be reused across many runs (e.g. eval series in tests).
    """

    def __init__(self, steps: Sequence[Step]) -> None:
        self.steps = list(steps)

    def send(self, req: ModelRequest) -> ModelResponse:
        turn = sum(1 for m in req.messages if m.get("role") == "assistant")
        if turn >= len(self.steps):
            raise ModelCallError("transport_error", "scripted model has no more steps")
        step = self.steps[turn]
        if callable(step) and not isinstance(step, dict):
            step = step(req)
        if isinstance(step, ModelCallError):
            raise step
        return parse_chat_response(step)


class ScriptedModel:
    def __init__(self, steps: Sequence[Step]) -> None:
        self.steps = list(steps)
        self.i = 0
        self.requests: list[ModelRequest] = []

    def send(self, req: ModelRequest) -> ModelResponse:
        self.requests.append(req)
        if self.i >= len(self.steps):
            raise ModelCallError("transport_error", "scripted model has no more steps")
        step = self.steps[self.i]
        self.i += 1
        if callable(step) and not isinstance(step, dict):
            step = step(req)
        if isinstance(step, ModelCallError):
            raise step
        return parse_chat_response(step)
