"""The single path to any model backend: logs every attempt and absorbs provider 429s.

Provider rate limits are infrastructure, not harness behaviour, so they are retried here
for every config identically (ADR-003). Daily-quota exhaustion is never retried.
"""

from __future__ import annotations

import time

from harnesslab.clock import Clock
from harnesslab.errors import ModelCallError
from harnesslab.model import ModelBackend
from harnesslab.policies.tokens import estimate_tokens
from harnesslab.runlog.logger import RunLogger
from harnesslab.types import ModelRequest, ModelResponse, Purpose

MAX_RATE_LIMIT_RETRIES = 3


class ModelGateway:
    def __init__(
        self, backend: ModelBackend, logger: RunLogger, provider: str, clock: Clock
    ) -> None:
        self.backend = backend
        self.logger = logger
        self.provider = provider
        self.clock = clock

    def call(self, req: ModelRequest, purpose: Purpose) -> ModelResponse:
        est = estimate_tokens(req.messages, req.tools)
        attempt = 0
        while True:
            t0 = time.perf_counter()
            try:
                resp = self.backend.send(req)
            except ModelCallError as err:
                latency = int((time.perf_counter() - t0) * 1000)
                self.logger.model_call(
                    purpose=purpose, provider=self.provider, request=req, response=None,
                    error=err, attempt=attempt, latency_ms=latency, est_prompt_tokens=est,
                )
                if err.kind == "rate_limited" and attempt < MAX_RATE_LIMIT_RETRIES:
                    wait = float(min(err.retry_after or 15.0 * (attempt + 1), 60.0))
                    self.logger.event("infra_retry", {"wait_s": wait, "attempt": attempt})
                    self.clock.sleep(wait)
                    attempt += 1
                    continue
                raise
            latency = int((time.perf_counter() - t0) * 1000)
            self.logger.model_call(
                purpose=purpose, provider=self.provider, request=req, response=resp,
                error=None, attempt=attempt, latency_ms=latency, est_prompt_tokens=est,
            )
            return resp
