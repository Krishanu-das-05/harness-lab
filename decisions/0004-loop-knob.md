# 0004. Loop knob: single-pass, plan-then-execute, ReAct
Status: Accepted      Date: 2026-10-27

## Context
The loop knob must differ only in control flow; tools, permissions, logging and budgets are
shared through `RunContext`, and every requested tool call must get one recorded result.

## Decision
- All loops use `model_turn` (step cap, model call, budget caps); every model call of any
  purpose counts toward `max_steps`, so loops are compared at equal model-call budgets.
- **react**: model, tools, observations, repeat; a reply without tool calls is the answer.
- **single_pass**: one user turn (`single_pass.txt`) asks for every call plus `finish` in one
  response; the calls run in order and the model never sees results. Tools without `finish`
  end with `max_steps` (its one step is used up).
- **plan_execute**: a `plan` call without tools (`plan.txt`) yields a numbered plan, parsed
  deterministically (at most `max_plan_steps`; unnumbered text becomes one step). Each step,
  then a final "call finish" step, gets up to `max_turns_per_plan_step` act turns; a reply
  without tool calls ends a step (on the final step it is the answer). No replanning. Tool
  calls in the planning reply are recorded as `not executed: planning turn (no tools)`.
  Plan, step and step-cap events are logged for the UI timeline.

## Alternatives
- Plan-execute with replanning after failures: becomes ReAct with extra calls; loses the
  contrast the knob is meant to measure.
- Not counting the planning call as a step: gives plan_execute a free model call.

## Consequences
- \+ Expected effects are testable: T02 single-pass sees only base.ini; T03 single-pass never
  reads NOTES.md.
- − Using `max_steps` for "the plan ran out of turns" overloads the stop reason; the
  `plan_step_cap` events tell the cases apart.

## Evidence
`tests/test_knobs.py` (single_pass / plan_execute sections, all loop x permission combos
pair every tool call and replay identically).

## Revisit when
Live runs show models routinely ignoring the single-turn or plan format.
