"""Exception types. Messages must never contain secrets."""

from __future__ import annotations

from typing import Any

# Model-call error kinds. rate_limited / quota_exhausted are infra (handled outside the knobs).
MODEL_ERROR_KINDS = (
    "http_error",
    "timeout",
    "transport_error",
    "rate_limited",
    "quota_exhausted",
    "injected",
    "local_quota_exhausted",
    "provider_configuration",
    # The provider refused one request as larger than its per-request token limit. This is
    # deterministic for a given prompt, so it is a recorded outcome, not a retried infra error.
    "request_too_large",
)


class ModelCallError(Exception):
    def __init__(
        self,
        kind: str,
        message: str = "",
        *,
        http_status: int | None = None,
        retry_after: float | None = None,
        body: dict[str, Any] | None = None,
    ) -> None:
        if kind not in MODEL_ERROR_KINDS:
            raise ValueError(f"unknown model error kind: {kind}")
        super().__init__(f"{kind}: {message}" if message else kind)
        self.kind = kind
        self.message = message
        self.http_status = http_status
        self.retry_after = retry_after
        self.body = body

    @property
    def is_infra(self) -> bool:
        return self.kind in (
            "rate_limited", "quota_exhausted", "local_quota_exhausted", "provider_configuration"
        )


class BudgetExceeded(Exception):
    """An auxiliary call used the remaining budget; do not dispatch another request."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


class ToolError(Exception):
    """A tool failed in a way the model should see as an observation."""


class ToolTimeout(ToolError):
    pass


class ReplayError(Exception):
    pass


class ReplayDivergence(ReplayError):
    def __init__(self, detail: dict[str, Any]) -> None:
        super().__init__(
            f"replay divergence at model call #{detail.get('call_index')} "
            f"(recorded seq {detail.get('recorded_seq')}): the harness built a different "
            f"request; first differing message index {detail.get('first_differing_message')}"
        )
        self.detail = detail


class ReplayExhausted(ReplayError):
    pass


class ReplayMismatch(ReplayError):
    """Recorded run cannot be replayed with the current config/task (hash differs)."""
