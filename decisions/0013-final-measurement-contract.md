# 0013. Final measurement contract and publication gate
Status: Accepted      Date: 2026-12-27

## Context

The targeted pilot is not a completed comparison. Publication needs all existing
configurations on every task, honest uncertainty, immutable execution provenance and
resumption without spending beyond the free quota.

## Decision

- `evals/full-v1.toml` is the final 90-cell, three-repeat plan. No new knobs/tasks. The old
  targeted `v1` dataset is legacy evidence, not part of these 270 runs.
- Run from a detached, pinned worktree. Every header includes an execution-source digest;
  config/prompt and task/checker hashes remain separate. UI, reports and docs are outside
  the execution digest so publishing observations does not change the measured harness.
- Count only current-digest/current-task, completed, nonsuperseded, non-infrastructure runs.
  Publication requires replay certification stamped for that same execution digest.
- Replay compares requests, ordered events, tools/approvals and full final-tree artifacts.
  It does not call a model and cannot silently fall back to a live backend.
- Check a durable local request ledger before each OpenRouter HTTP attempt. Default local
  cap: 45/day, UTC, with five requests reserved. Failed requests count; synthetic injected
  errors and metadata endpoints do not spend inference quota. Provider limits still apply.
- All success comparisons wait until all 270 planned runs are certified. Use Wilson 95%
  intervals for success, Newcombe 95% intervals for differences, and Holm-adjusted two-sided
  Fisher p <= 0.05 for directional verdicts. Show the unadjusted intervals as such.
- Cost/token deltas and failure types are descriptive. Distinguish checker success from
  stop reason and from co-occurring denial/fault evidence; do not invent causal labels.

## Consequences

- Free-tier completion takes weeks, not one session. Incomplete data is progress only.
- At N=3, even the strongest task-level split cannot reject the prespecified exact-test
  null. This is intentionally honest; the observable sizes/mechanisms remain useful.
- Execution/checker changes invalidate affected evidence. Fix measurement bugs before
  spending the final quota; do not alter code to make existing recordings certify.
- Live Groq demo runs, scripted audit examples and legacy recordings never enter the final
  experiment's conclusions.

## Evidence

`tests/test_measurement_audit.py`, `tests/test_evals.py`, `docs/audit.md`.
