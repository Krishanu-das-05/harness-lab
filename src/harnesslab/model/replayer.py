"""Replay backend: serves recorded responses in order; any mismatch raises immediately."""

from __future__ import annotations

import difflib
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
    retry_after_s: float | None = None


def describe_divergence(
    recorded: dict[str, Any], actual: dict[str, Any], call_index: int, seq: int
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
    detail: dict[str, Any] = {"call_index": call_index, "recorded_seq": seq,
                              "first_differing_message": first}
    if first is None:
        detail["differing_keys"] = sorted(
            k for k in set(recorded) | set(actual)
            if k != "messages" and recorded.get(k) != actual.get(k)
        )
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
    """Never returns a recording for a request that doesn't match it."""

    def __init__(self, calls: list[RecordedCall]) -> None:
        self.calls = sorted(calls, key=lambda c: c.seq)
        self.i = 0

    @property
    def remaining(self) -> int:
        return len(self.calls) - self.i

    def send(self, req: ModelRequest) -> ModelResponse:
        if self.i >= len(self.calls):
            raise ReplayExhausted(
                f"harness requested model call #{self.i} but only {len(self.calls)} were recorded"
            )
        rec = self.calls[self.i]
        if req.hash() != rec.request_hash:
            raise ReplayDivergence(describe_divergence(rec.request_json, req.body(), self.i,
                                                       rec.seq))
        self.i += 1
        if rec.status != "ok":
            raise ModelCallError(
                rec.status, rec.error_message or "", http_status=rec.http_status,
                retry_after=rec.retry_after_s, body=rec.response_json,
            )
        if rec.response_json is None:
            raise ModelCallError("transport_error", "recorded response missing")
        return parse_chat_response(rec.response_json)
