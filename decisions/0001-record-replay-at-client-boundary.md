# 0001. Record/replay at the model-client boundary, strict and network-free
Status: Accepted      Date: 2026-10-22

## Context
Free OpenRouter models allow 50 requests/day. Every harness comparison must be reproducible,
inspectable step by step, and re-checkable after code changes without spending quota. Model
output is the only thing we cannot reproduce; tools, prompts, permissions and the loop are our
own code.

## Decision
- **One gateway.** All model traffic goes through `ModelGateway`, which logs every attempt
  (successes *and* failures, including provider 429s with their `retry-after`) with a
  canonical request hash and the raw response body. Request headers (which carry the API key)
  are never recorded.
- **A header per run.** The first event, `run_started`, is a versioned header with model,
  provider, knobs, params, prompt version + digest, task spec hash and seed. Replay rebuilds
  the run from it and refuses (`ReplayMismatch`) if prompts, config or the task changed.
- **Strict replay.** `Replayer` serves recorded responses in order. If the harness builds a
  request whose hash differs from the next recording, it raises `ReplayDivergence` naming the
  call and the first differing message; it never returns a recording for a mismatching
  request. Recorded failures are re-raised so error handling takes the same path; a fake
  clock makes waits instant.
- **Tools re-run for real** (`replay_model` mode), so replay also proves tool output is
  deterministic (normalized `/work` paths, POSIX separators, no timings).
- **Identical means** every recording consumed and the same ordered event signature: header
  (minus mode/git sha/version), every model call (purpose, status, request hash, response
  hash), every tool call (id, name, decision, status, result hash), checker verdict and
  subchecks, and the final stop reason. Replay never constructs an HTTP client; a test
  fails if any socket or HTTP client is touched during replay.

## Alternatives
- Cache by request hash (VCR-style): hides divergence instead of reporting where it happened.
- A "warn and continue" replay mode: removed; it returns recordings for requests that no
  longer match, which is exactly what replay must never do.
- Record tool results and never re-run tools: cannot detect harness/tool regressions.
- Use the OpenAI SDK: silent default retries would make `recovery=none` a lie.

## Consequences
- \+ Zero-quota regression testing; every run is explainable step by step.
- \+ The stricter signature already caught a bug: a recorded `retry-after` was not stored, so
  replay recomputed a different wait.
- − Any prompt or tool-output change invalidates recordings (by design); re-record.
- − Request bodies grow quadratically with full history (fine at v1 scale).

## Evidence
`tests/test_scripted_runs.py` (oracle replays, divergence error, tool drift, no-network
tripwire, header tampering) and `tests/test_http_and_security.py` (recordings contain no key).

## Revisit when
Recorded bodies exceed ~200 MB (add compression), or a provider becomes streaming-only.
