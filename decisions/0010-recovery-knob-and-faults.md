# 0010. Recovery knob and deterministic fault injection
Status: Accepted      Date: 2026-10-27

## Context
Free endpoints fail transiently, but not on demand. To compare `recovery=none` with `retry`
fairly, every config must face the same faults, and replay must reproduce them.

## Decision
- **none**: no retries; only the 300 s safety ceilings. Errors surface to the loop.
- **retry**: transient model errors (timeout, transport, injected, 5xx; never 4xx) and tool
  timeouts are retried up to `max_retries` times with backoff `base * 2^attempt` capped at
  `backoff_max_s`, through the gateway clock (instant on replay). Tight timeouts
  (`model_timeout_s`, `tool_timeout_s`). Each retry is a `retry` event and counts in
  `runs.retries`; retries are attempts of the same step.
- **Faults**: a task's `[fault_profile]` lists failing model-call attempts and tool calls
  (1-based). Model faults wrap the backend in record mode only (replay re-raises the recorded
  injected error); tool faults raise `ToolTimeout` before the tool runs and are re-applied
  on replay. Counted in `runs.faults_injected`.
- The quota guard uses `max_model_calls` (`max_steps x (1 + max_retries)` with retry).

## Alternatives
- Random faults with a seed: harder to reason about per task; same outcome as fixed indices.
- Injecting faults in the HTTP client: would not reach tools and is invisible to replay.

## Consequences
- \+ T08 (tool timeouts) and T09 (model faults) isolate the knob.
- − Injected faults are synthetic; real provider failures are counted separately.

## Evidence
`tests/test_context_verify_recovery.py` (recovery section).

## Revisit when
Live runs show real failure modes the profile cannot express (e.g. truncated responses).
