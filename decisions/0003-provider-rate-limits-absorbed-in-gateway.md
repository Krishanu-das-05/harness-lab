# 0003. Provider rate limits are absorbed in the gateway, for every config alike
Status: Accepted      Date: 2026-10-27

## Context
Free endpoints return 429s with `retry-after` under load. That is provider queueing, not
harness behaviour; if it surfaced as `model_error`, the `recovery` knob would be measuring the
provider. But `recovery=none` must stay honest: the harness itself never retries for it.

## Decision
`ModelGateway` retries `rate_limited` errors up to `MAX_RATE_LIMIT_RETRIES` (3), waiting
`retry-after` (or 15 s x attempt, capped at 60 s) through the injected `Clock`. Every attempt
is logged, each wait is an `infra_retry` event, and the recorded `retry_after_s` makes replay
wait the same (instantly, with the fake clock). Daily quota exhaustion is never retried; a
series run treats `rate_limited`/`quota_exhausted` as infrastructure and reruns the repeat.

## Alternatives
- Let the `recovery` knob handle 429s: confounds the knob with provider load.
- Unbounded retries: a run could hang for hours on a congested free endpoint.

## Consequences
- \+ Knob comparisons are not skewed by provider rate limiting; infra retries are counted
  separately (`runs.infra_retries`).
- − Waits inflate wall time; latency metrics must use model time, not wall time.

## Evidence
`tests/test_loop_invariants.py::test_rate_limit_retries_are_bounded`,
`tests/test_scripted_runs.py::test_rate_limit_is_absorbed_outside_the_knobs`.

## Revisit when
A provider signals rate limits differently (e.g. streaming errors), or paid endpoints are used.
