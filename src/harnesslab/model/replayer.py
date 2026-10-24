"""Replay backend: serves recorded responses in order and detects divergence per call."""

from __future__ import annotations

import difflib
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from harnesslab.errors import ModelCallError, ReplayDivergence, ReplayExhausted
from harnesslab.model.parsing import parse_chat_response
from harnesslab.types import ModelRequest, ModelResponse, canonical_json


@dataclass(frozen=True)
class RecordedCall:
    seq: int
    attempt: int
    request_hash: str
    request_json: dict[str, Any]
    status: str
    http_status: int | None
    error_message: str | None
    response_json: dict[str, Any] | None


def describe_divergence(
    recorded: dict[str, Any], actual: dict[str, Any], call_index: int
) -> dict[str, Any]:
    rec_msgs = recorded.get("messages", [])
    act_msgs = actual.get("messages", [])
    first = next(
        (
            i
            for i in range(max(len(rec_msgs), len(act_msgs)))
            if i >= len(rec_msgs) or i >= len(act_msgs) or rec_msgs[i] != act_msgs[i]
        ),
        None,
    )
    detail: dict[str, Any] = {"call_index": call_index, "first_differing_message": first}
    if first is None:
        keys = sorted(
            k for k in set(recorded) | set(actual)
            if k != "messages" and recorded.get(k) != actual.get(k)
        )
        detail["differing_keys"] = keys
        return detail
    rec = canonical_json(rec_msgs[first]) if first < len(rec_msgs) else "<missing>"
    act = canonical_json(act_msgs[first]) if first < len(act_msgs) else "<missing>"
    diff = difflib.unified_diff(
        [rec[i : i + 100] for i in range(0, len(rec), 100)],
        [act[i : i + 100] for i in range(0, len(act), 100)],
        "recorded", "replayed", lineterm="", n=1,
    )
    detail["diff"] = "\n".join(list(diff)[:40])
    return detail


class Replayer:
    def __init__(
        self,
        calls: list[RecordedCall],
        *,
        strict: bool = True,
        on_divergence: Callable[[dict[str, Any]], None] | None = None,
    ) -> None:
        self.calls = sorted(calls, key=lambda c: c.seq)
        self.strict = strict
        self.on_divergence = on_divergence
        self.i = 0
        self.divergences: list[dict[str, Any]] = []

    @property
    def remaining(self) -> int:
        return len(self.calls) - self.i

    def send(self, req: ModelRequest) -> ModelResponse:
        if self.i >= len(self.calls):
            raise ReplayExhausted(
                f"harness requested model call #{self.i} but only {len(self.calls)} were recorded"
            )
        rec = self.calls[self.i]
        index = self.i
        self.i += 1
        if req.hash() != rec.request_hash:
            detail = describe_divergence(rec.request_json, req.body(), index)
            self.divergences.append(detail)
            if self.strict:
                raise ReplayDivergence(detail)
            if self.on_divergence:
                self.on_divergence(detail)
        if rec.status != "ok":
            raise ModelCallError(
                rec.status, rec.error_message or "", http_status=rec.http_status,
                body=rec.response_json,
            )
        if rec.response_json is None:
            raise ModelCallError("transport_error", "recorded response missing")
        return parse_chat_response(rec.response_json)
