"""Context knob: full history, sliding window, compaction (ADR-0007).

Strategies shape the messages for the next model call against a harness-enforced prompt
budget (`context_budget_tokens`, measured with the deterministic estimate). The first two
messages (system prompt + task) are always kept, and an assistant message is never separated
from the tool results that answer it.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Protocol

from harnesslab.policies.tokens import estimate_tokens

if TYPE_CHECKING:
    from harnesslab.runtime import RunContext

Message = dict[str, Any]
HEAD = 2  # system prompt + task message


class ContextStrategy(Protocol):
    name: str

    def prepare(self, messages: list[Message], ctx: RunContext) -> list[Message]: ...


def units(messages: list[Message]) -> list[list[Message]]:
    """Group the history after the head into atomic units: an assistant message together with
    the tool messages that follow it, or a single user message."""
    out: list[list[Message]] = []
    for msg in messages[HEAD:]:
        if msg["role"] == "tool" and out:
            out[-1].append(msg)
        else:
            out.append([msg])
    return out


class FullHistory:
    name = "full"

    def prepare(self, messages: list[Message], ctx: RunContext) -> list[Message]:
        return list(messages)


def flat(parts: list[list[Message]]) -> list[Message]:
    return [m for u in parts for m in u]


def fit(head: list[Message], parts: list[list[Message]], budget: int, reserve: int = 0) -> int:
    """How many of the newest units fit the budget together with the head (at least one)."""
    n = 1
    while n < len(parts) and estimate_tokens(head + flat(parts[-(n + 1):])) + reserve <= budget:
        n += 1
    return n


NOTE_RESERVE_TOKENS = 50


class SlidingWindow:
    """Drop the oldest units until the prompt fits the budget; say how many were dropped."""

    name = "sliding_window"

    def prepare(self, messages: list[Message], ctx: RunContext) -> list[Message]:
        budget = ctx.config.params.context_budget_tokens
        parts = units(messages)
        if estimate_tokens(messages) <= budget or len(parts) < 2:
            return list(messages)
        n = fit(messages[:HEAD], parts, budget, NOTE_RESERVE_TOKENS)
        count = len(flat(parts[:-n]))
        note = {"role": "user", "content": ctx.prompt("window_note", count=str(count))}
        out = messages[:HEAD] + [note] + flat(parts[-n:])
        ctx.logger.event("context_window", {"dropped_messages": count,
                                            "est_tokens": estimate_tokens(out)})
        return out


def transcript(parts: list[list[Message]]) -> str:
    """Plain-text rendering of history units for the summarizer (deterministic)."""
    lines: list[str] = []
    for msg in (m for u in parts for m in u):
        role = msg["role"]
        if role == "tool":
            text = str(msg.get("content", ""))
            lines.append(f"[tool result {msg.get('tool_call_id')}]\n{text}")
            continue
        if msg.get("content"):
            lines.append(f"[{role}]\n{msg['content']}")
        for tc in msg.get("tool_calls") or []:
            fn = tc["function"]
            lines.append(f"[{role} calls {fn['name']} ({tc['id']})] {fn['arguments']}")
    return "\n\n".join(lines)


class Compaction:
    """When over budget, summarize older units with a `compact` model call and keep the last
    `compact_keep_units` verbatim. The summary replaces them in the run state for good.

    A compaction call counts as a step. With no step left, it falls back to the sliding
    window for this call, so the prompt still respects the budget.
    """

    name = "compaction"

    def prepare(self, messages: list[Message], ctx: RunContext) -> list[Message]:
        params, state = ctx.config.params, ctx.state
        budget = params.context_budget_tokens
        if estimate_tokens(messages) <= budget:
            return list(messages)
        parts = units(messages)
        keep = params.compact_keep_units
        if len(parts) <= keep:
            return list(messages)
        if state.step >= params.max_steps:
            return SlidingWindow().prepare(messages, ctx)
        old, recent = parts[:-keep], parts[-keep:]
        state.step += 1
        resp = ctx.complete(
            [{"role": "system", "content": ctx.prompt("compact")},
             {"role": "user", "content": transcript(old)}],
            purpose="compact", max_tokens=params.compact_max_tokens,
        )
        for call in resp.tool_calls:
            ctx.skip(call, "compaction turn (no tools)")
        summary = (resp.content or "").strip() or "(no summary)"
        summary_msg = {"role": "user", "content": ctx.prompt("compact_summary", summary=summary)}
        compacted = messages[:HEAD] + [summary_msg] + flat(recent)
        ctx.logger.event("compaction", {
            "compacted_messages": len(flat(old)),
            "summary_chars": len(summary),
            "est_tokens_before": estimate_tokens(messages),
            "est_tokens_after": estimate_tokens(compacted),
        })
        state.messages[:] = compacted
        return SlidingWindow().prepare(compacted, ctx)
