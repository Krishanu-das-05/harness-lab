# 0001. Record/replay at the model-client boundary, with replay certification
Status: Accepted      Date: 2026-10-20

## Context
Free OpenRouter models allow 50 requests/day. Every harness comparison must be reproducible,
inspectable step by step, and re-checkable after code changes without spending quota. Model
output is the only thing we cannot reproduce; tools, prompts, permissions and context handling
are our own code.

## Decision
All model traffic (act, plan, compact, verify, assist) goes through one `ModelGateway`, which
logs every attempt (successes *and* failures) with a canonical request hash and the raw
response body (never headers). Replay swaps the live backend for a `Replayer` that serves the
recorded responses in order, re-raises recorded failures, and checks each request hash.
Tools are re-executed for real (`replay_model` mode), so replay also verifies that tool output
is deterministic. Determinism rules: injected clock (fake in replay), seeded RNG, normalized tool
output (`/work` paths, POSIX separators, no timings), deterministic token estimate, and a
recorded deadline step. Replay refuses to run if the `config_id` (which includes a prompt
digest) or the task `spec_hash` changed. `eval certify` (Oct 31) uses replay to keep old runs
valid after harness changes.

## Alternatives
- Cache by request hash (VCR-style): hides divergence instead of reporting where it happened.
- Record tool results too and never re-run tools: cannot detect harness/tool regressions;
  kept only as the optional `replay_full` mode.
- Use the OpenAI SDK: silent default retries would make `recovery=none` a lie.

## Consequences
- \+ Zero-quota regression testing; every run is explainable step by step in the UI.
- \+ Divergence reports point at the first differing message.
- − Any prompt or tool-output change invalidates recordings (by design); must re-record or
  certify.
- − Request bodies grow quadratically with full history (fine for SQLite/Neon at v1 scale).

## Evidence
`tests/test_scripted_runs.py`: oracle runs for T01–T03 replay with 0 divergences and identical
tool traces; recorded 5xx and 429 paths replay identically; tampered hashes are detected in
strict and warn modes.

## Revisit when
Recorded bodies exceed ~200 MB (add compression), or a provider makes responses non-replayable
(e.g. streaming-only).
