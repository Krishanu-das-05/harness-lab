# 0009. Verification knob: none or a separate verifier step with feedback
Status: Accepted      Date: 2026-10-27

## Context
A verdict that cannot change the outcome measures nothing. A verifier that sees the hidden
checker would be cheating. The verifier must be a harness component: a second model call.

## Decision
After the loop ends with `final_answer`, `ModelVerifier` makes one `verify` call with a fresh
context: the task, the final answer and the workspace diff (`verify.txt`), no tools. The first
word decides: PASS, FAIL, otherwise "unclear" (treated like pass). On FAIL, the feedback is
appended as a user turn (`verify_feedback.txt`), the stop is cleared (`RunState.resume`) and
the same loop runs again, up to `max_verify_rounds`; then the verifier runs again. Verifier
calls count as steps; with no step left it is skipped. Every verdict is logged; the run row
stores the last one. Pass/fail still comes only from the checker.

## Alternatives
- Verifier with tools (could run tests): duplicates the agent and blurs the knob.
- Re-running the loop from scratch on FAIL: discards useful work.

## Consequences
- \+ T07 (tests pass, spec violated) shows whether review catches what tests do not.
- − single_pass gets a second pass and plan_execute re-plans after a FAIL; documented as the
  knob's effect on those loops.

## Evidence
`tests/test_context_verify_recovery.py` (verification section).

## Revisit when
Verifiers say PASS on most failing runs (then the prompt or the evidence is too weak).
