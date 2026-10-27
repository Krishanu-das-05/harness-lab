# 0007. Context knob: full history, sliding window, compaction
Status: Accepted      Date: 2026-10-27

## Context
Long tasks outgrow a model's useful context long before its hard limit. The knob must shape
only what the next model call sees, against a budget the harness enforces itself (provider
limits differ and free endpoints rarely report them).

## Decision
- All strategies plug into `RunContext.prepare_messages`. The budget is
  `context_budget_tokens` measured with the deterministic estimate (chars / 3.5), so replay
  trims identically on every machine.
- History after the system prompt and task message is grouped into units (an assistant
  message plus the tool results that answer it, or a single user message); units are never
  split, so every request stays a valid tool-call transcript.
- **full**: pass-through (only the run-level `max_run_tokens` cap applies).
- **sliding_window**: keep the newest units that fit, insert a note saying how many messages
  were removed (`window_note.txt`), log a `context_window` event. The run state keeps the full
  history; only the request is trimmed.
- **compaction**: when over budget, a `compact` model call (`compact.txt`) summarizes all but
  the newest `compact_keep_units` units; the summary replaces them in the run state for good.
  The call counts as a step; with no step left it falls back to the sliding window.

## Alternatives
- Trim by message count: ignores that tool outputs vary 100x in size.
- Re-summarize on every call without mutating state: costs a model call per step.

## Consequences
- \+ T04/T05 can measure "forgetting" (window) versus "lossy memory" (compaction).
- − The estimate is not the provider's tokenizer; it is calibrated against reported usage
  (`est_prompt_tokens` vs `prompt_tokens`) and is the same for all configs.

## Evidence
`tests/test_context_verify_recovery.py` (context section).

## Revisit when
Estimate and reported usage diverge by more than 30% on live runs.
