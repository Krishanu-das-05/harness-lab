"""Offline estimate of Groq request sizes for the long-context tasks (ADR-0015).

`openai/gpt-oss-120b` uses the o200k tokenizer, which first splits text with a regex and then
applies BPE inside each piece, so every pre-token is at least one token. We count pre-tokens
with an ASCII version of that regex and scale them with coefficients fitted to the
provider-reported `prompt_tokens` of recorded Groq requests
(`scripts/calibrate_groq_tokens.py`). Nothing here calls a model.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from typing import Any

from harnesslab.harness import execute_run
from harnesslab.model.parsing import parse_chat_response
from harnesslab.model.scripted import reply
from harnesslab.policies.tokens import estimate_tokens
from harnesslab.taskspec import load_task
from harnesslab.types import ModelRequest, ModelResponse, canonical_json
from tests.conftest import scripted_config

_CONTRACTIONS = r"(?i:'s|'t|'re|'ve|'m|'ll|'d)?"
PRETOKEN = re.compile(
    rf"[^\r\nA-Za-z0-9]?[A-Z]*[a-z]+{_CONTRACTIONS}"
    rf"|[^\r\nA-Za-z0-9]?[A-Z]+[a-z]*{_CONTRACTIONS}"
    r"|[0-9]{1,3}"
    r"| ?[^\sA-Za-z0-9]+[\r\n/]*"
    r"|\s*[\r\n]+"
    r"|\s+(?!\S)"
    r"|\s+"
)

# Fitted by scripts/calibrate_groq_tokens.py on 148 Groq-counted requests (T01, T02, T05):
# groq_prompt_tokens ~= INTERCEPT + PER_PRETOKEN * message_pretokens
#                       + PER_MESSAGE * messages + PER_TOOL_PRETOKEN * tool_schema_pretokens
INTERCEPT = 59.90
PER_PRETOKEN = 1.0263
PER_MESSAGE = 9.026
PER_TOOL_PRETOKEN = 1.0466
# Safety margins from calibration: the largest relative under-prediction on large requests
# (>= 2,000 tokens, n=14) and the largest absolute under-prediction on any request. The
# absolute one comes from identical small requests that Groq sometimes counted ~500 tokens
# higher; it is added in full to be conservative.
WORST_RELATIVE = 0.0029
WORST_ABSOLUTE = 730

GROQ_REQUEST_LIMIT = 8000
SAFE_PEAK = 7250  # worst-case estimate must leave >= 750 tokens for longer replies


def pretokens(text: str) -> int:
    return len(PRETOKEN.findall(text))


def features(body: dict[str, Any]) -> tuple[int, int, int]:
    """(message pre-tokens, message count, tool-schema pre-tokens) of a request body."""
    text = 0
    for msg in body.get("messages", []):
        content = msg.get("content")
        if isinstance(content, str):
            text += pretokens(content)
        for tc in msg.get("tool_calls") or []:
            fn = tc.get("function") or {}
            text += pretokens(str(fn.get("name", ""))) + pretokens(str(fn.get("arguments", "")))
    return text, len(body.get("messages", [])), pretokens(canonical_json(body.get("tools") or []))


def groq_tokens_from(f: tuple[int, int, int]) -> float:
    text, messages, tools = f
    return (INTERCEPT + PER_PRETOKEN * text + PER_MESSAGE * messages
            + PER_TOOL_PRETOKEN * tools)


def groq_tokens(body: dict[str, Any]) -> float:
    return groq_tokens_from(features(body))


def safe_groq_tokens(body: dict[str, Any]) -> float:
    return groq_tokens(body) * (1 + WORST_RELATIVE) + WORST_ABSOLUTE


class FullReader:
    """A diligent full-history agent: list the workspace, read every file to the end in
    read_file-sized chunks (one call per turn), then answer correctly."""

    def __init__(self, task_id: str) -> None:
        task = load_task(task_id)
        root = task.workspace_dir
        self.files = sorted(p.relative_to(root).as_posix() for p in root.rglob("*")
                            if p.is_file())
        self.answer = (task.solution_dir / "_answer.txt").read_text(encoding="utf-8").strip()
        self.requests: list[ModelRequest] = []
        self.history: list[tuple[str, dict[str, Any]]] = []
        self.pending: list[tuple[str, dict[str, Any]]] = [("list_dir", {"path": "."})]
        self.pending += [("read_file", {"path": f}) for f in self.files]

    def send(self, req: ModelRequest) -> ModelResponse:
        self.requests.append(req)
        turn = len(self.requests)
        last = req.messages[-1]
        if last.get("role") == "tool":
            found = re.search(r"use start_line=(\d+) to continue", str(last.get("content")))
            prev = self.history[-1] if self.history else None
            if found and prev and prev[0] == "read_file":
                self.pending.insert(0, ("read_file", {"path": prev[1]["path"],
                                                      "start_line": int(found.group(1))}))
        step = self.pending.pop(0) if self.pending else ("finish", {"answer": self.answer})
        self.history.append(step)
        return parse_chat_response(reply(calls=[step], turn=turn))


def full_history_profile(engine: Any, task_id: str, knobs: dict[str, str] | None = None,
                         estimate: Callable[[dict[str, Any]], float] = safe_groq_tokens
                         ) -> dict[str, Any]:
    reader = FullReader(task_id)
    result = execute_run(load_task(task_id), scripted_config(knobs), engine=engine,
                         backend=reader, mode="scripted")
    bodies = [r.body() for r in reader.requests]
    return {
        "result": result,
        "requests": len(bodies),
        "peak_groq": max(estimate(b) for b in bodies),
        "peak_harness": max(estimate_tokens(r.messages) for r in reader.requests),
        "harness_per_request": [estimate_tokens(r.messages) for r in reader.requests],
        "groq_per_request": [round(estimate(b)) for b in bodies],
    }
