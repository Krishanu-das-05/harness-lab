"""Append-only run logger. Every model call, tool call and event gets the next per-run seq.

Observers receive a compact timeline event for each write (the UI's live stream hooks in here).
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import asdict, dataclass
from typing import Any

from sqlalchemy import Engine
from sqlalchemy.orm import Session

from harnesslab.errors import ModelCallError
from harnesslab.runlog.schema import (
    ArtifactRow,
    EventRow,
    ModelCallRow,
    RunRow,
    ToolCallRow,
    utcnow,
)
from harnesslab.types import ModelRequest, ModelResponse, ToolCall, ToolResult, sha256_hex

Observer = Callable[[dict[str, Any]], None]


@dataclass
class RunMetrics:
    """Logging counters only. Loop state (steps, tokens, cost, stop reason) is in RunState."""

    model_calls: int = 0
    tool_calls: int = 0
    est_prompt_tokens: int = 0
    model_ms: int = 0
    tool_ms: int = 0
    infra_retries: int = 0
    permission_denials: int = 0
    approvals_requested: int = 0
    malformed_tool_calls: int = 0
    divergences: int = 0
    retries: int = 0
    faults_injected: int = 0


class RunLogger:
    def __init__(self, engine: Engine, run_id: str, observers: Iterable[Observer] = ()) -> None:
        self.engine = engine
        self.run_id = run_id
        self.observers = list(observers)
        self.seq = 0
        self.metrics = RunMetrics()

    def next_seq(self) -> int:
        self.seq += 1
        return self.seq

    def _add(self, row: Any) -> None:
        with Session(self.engine) as s:
            s.add(row)
            s.commit()

    def _emit(self, seq: int, kind: str, payload: dict[str, Any]) -> None:
        event = {"run_id": self.run_id, "seq": seq, "kind": kind, "payload": payload}
        for observer in self.observers:
            observer(event)

    def start(self, **fields: Any) -> None:
        self._add(RunRow(run_id=self.run_id, **fields))

    def model_call(
        self,
        *,
        purpose: str,
        provider: str,
        request: ModelRequest,
        response: ModelResponse | None,
        error: ModelCallError | None,
        attempt: int,
        latency_ms: int,
        est_prompt_tokens: int,
    ) -> int:
        seq = self.next_seq()
        m = self.metrics
        m.model_calls += 1
        m.model_ms += latency_ms
        m.est_prompt_tokens += est_prompt_tokens
        row = ModelCallRow(
            run_id=self.run_id, seq=seq, attempt=attempt, purpose=purpose, provider=provider,
            request_hash=request.hash(), request_json=request.body(),
            latency_ms=latency_ms, est_prompt_tokens=est_prompt_tokens,
        )
        if response is not None:
            u = response.usage
            row.status = "ok"
            row.response_json = response.raw
            row.provider_returned = response.provider_returned
            row.model_returned = response.model_returned
            row.finish_reason = response.finish_reason
            row.prompt_tokens = u.prompt_tokens
            row.completion_tokens = u.completion_tokens
            row.reasoning_tokens = u.reasoning_tokens
            row.cached_tokens = u.cached_tokens
            row.cost_usd = u.cost_usd
            payload = {
                "purpose": purpose,
                "status": "ok",
                "content": response.content,
                "tool_calls": [{"id": t.id, "name": t.name, "args": t.arguments}
                               for t in response.tool_calls],
                "prompt_tokens": u.prompt_tokens,
                "completion_tokens": u.completion_tokens,
                "est_prompt_tokens": est_prompt_tokens,
                "latency_ms": latency_ms,
            }
        else:
            assert error is not None
            if error.kind == "injected":
                m.faults_injected += 1
            row.status = error.kind
            row.http_status = error.http_status
            row.error_message = error.message
            row.retry_after_s = error.retry_after
            row.response_json = error.body
            payload = {"purpose": purpose, "status": error.kind, "error": error.message,
                       "http_status": error.http_status, "latency_ms": latency_ms}
        self._add(row)
        self._emit(seq, "model_call", payload)
        return seq

    def tool_call(
        self,
        *,
        call: ToolCall,
        decision: str,
        decision_reason: str | None,
        decided_by: str,
        result: ToolResult,
        full_len: int,
        duration_ms: int,
        attempt: int = 0,
    ) -> int:
        seq = self.next_seq()
        m = self.metrics
        m.tool_calls += 1
        m.tool_ms += duration_ms
        if decision in ("deny", "ask_denied"):
            m.permission_denials += 1
        if decision.startswith("ask_"):
            m.approvals_requested += 1
        self._add(
            ToolCallRow(
                run_id=self.run_id, seq=seq, attempt=attempt, tool_call_id=call.id,
                tool_name=call.name, args_json=call.arguments,
                args_parse_error=call.parse_error, decision=decision,
                decision_reason=decision_reason, decided_by=decided_by, status=result.status,
                result_text=result.text, result_hash=sha256_hex(result.text),
                full_len=full_len, duration_ms=duration_ms,
            )
        )
        self._emit(seq, "tool_call", {
            "tool_call_id": call.id, "name": call.name, "args": call.arguments,
            "decision": decision, "decision_reason": decision_reason, "status": result.status,
            "result": result.text, "duration_ms": duration_ms,
        })
        return seq

    def event(self, kind: str, payload: dict[str, Any] | None = None) -> int:
        seq = self.next_seq()
        payload = payload or {}
        if kind == "malformed_tool_call":
            self.metrics.malformed_tool_calls += 1
        elif kind == "divergence":
            self.metrics.divergences += 1
        elif kind == "infra_retry":
            self.metrics.infra_retries += 1
        elif kind == "retry":
            self.metrics.retries += 1
        elif kind == "fault_injected":
            self.metrics.faults_injected += 1
        self._add(EventRow(run_id=self.run_id, seq=seq, kind=kind, payload_json=payload))
        self._emit(seq, kind, payload)
        return seq

    def artifact(self, kind: str, content: str) -> None:
        self._add(ArtifactRow(run_id=self.run_id, kind=kind, content=content))

    def finish(self, **fields: Any) -> None:
        with Session(self.engine) as s:
            row = s.get(RunRow, self.run_id)
            assert row is not None
            for key, value in {**asdict(self.metrics), **fields}.items():
                setattr(row, key, value)
            row.ended_at = utcnow()
            s.commit()
