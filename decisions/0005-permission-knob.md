# 0005. Permission knob: allow-all, allowlist, ask-first with a simulated approver
Status: Accepted      Date: 2026-10-27

## Context
Permissions trade safety against capability. Evals must be unattended and deterministic, so
"ask-first" cannot wait for a human during an eval.

## Decision
- **allow_all**: every call in the task's toolset runs.
- **allowlist**: a fixed, task-independent list of tool names (`params.allowlist_tools`;
  default: read tools, `edit_file`, `write_file`, `run_tests`, `finish`). It is deliberately
  not tuned per task, so its capability cost shows (T03 cannot delete build/).
- **ask_first**: every call except control tools (`finish`) asks an approver. In evals the
  `SimulatedApprover` applies the task's `[approver_rules]`: deny rules win, then approve
  rules, otherwise deny. Rules match tool name (or `*`) and an optional case-insensitive
  glob on the normalized workspace path; a path that escapes the sandbox matches no path
  rule. Rules are validated when the task loads. A human approver for the live demo plugs
  into the same `Approver` protocol later.

## Alternatives
- Ask only for writes/exec: reads of secrets (T03 `private/`) would pass unasked.
- Approve-by-default approver: hides the cost of rules that are missing.

## Consequences
- \+ Approval friction is measurable (`runs.approvals_requested`, `permission_denials`).
- − Every task needs approver rules for ask_first to be fair; the rules are part of the task
  (and its `spec_hash`).
- − Path rules do not see `search` results across the workspace; tasks that combine `search`
  with secrets need a tool-level deny rule.

## Evidence
`tests/test_knobs.py` (allowlist and ask_first sections).

## Revisit when
A task needs content-aware rules (e.g. refusing edits that paste secrets).
