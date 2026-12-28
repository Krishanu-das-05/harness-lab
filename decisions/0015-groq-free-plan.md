# 0015. Run the final evaluation on Groq's free plan
Status: Accepted      Date: 2026-12-28      Supersedes the model choice in 0014

## Evidence

The ADR-0014 replacement (`google/gemma-4-26b-a4b-it:free` on OpenRouter) returned upstream
HTTP 429 "temporarily rate-limited upstream" on two consecutive attempts, each costing about
four of the 45 local daily requests. Both attempts were excluded as infrastructure. At
OpenRouter's 50 requests/day the 270-run plan needed about 36 days even without congestion.
No final observation had been certified.

Groq's free plan, measured from response headers on this account:

| Model | Requests/day | Tokens/min | Tokens/day | Tool probe |
| --- | --- | --- | --- | --- |
| openai/gpt-oss-120b | 100 | 8,000 | 200,000 | passed |
| qwen/qwen3.8-27b | 100 | 8,000 | 200,000 | passed |

`gpt-oss-120b` was chosen before any task-success evidence: it is the larger open-weight
model with native function calling. A single over-limit request returns HTTP 413 "Request
too large ... tokens per minute (TPM): Limit 8000"; `max_tokens` does not count toward it.

## Decision

All nine configurations use `provider = "groq"`, `model = "openai/gpt-oss-120b"`. Knobs,
prompts, tasks, checkers, shared budgets and the three-repeat design are unchanged.

Provider handling, identical for every configuration:

- **Daily ledger.** A separate durable ledger (`request-budget-groq.sqlite3`) caps local
  spending at 95 of 100 requests per UTC day, reserving each request before it is sent.
- **Token pacing.** The client reads `x-ratelimit-remaining-tokens` and
  `x-ratelimit-reset-tokens` and waits for the per-minute window rather than provoking a
  429. Recorded model latency therefore includes this provider-imposed wait.
- **Request-size refusals are outcomes, not infrastructure.** A 413 is deterministic for a
  given prompt, so retrying or excluding it would either loop forever or hide a systematic
  effect. It ends the run as `model_error` with `error_kind = request_too_large`, shown as
  its own failure type ("Provider request-size limit").
- **Redaction.** Provider organization/account identifiers in error bodies are redacted
  before anything is recorded or exported.

- **Malformed generations reach the harness.** Groq validates tool calls server-side and
  answers HTTP 400 (`tool_use_failed`, `output_parse_failed`) when the model's output is
  not a valid reply or tool call. Other providers return such output, and the executor
  answers it as an unknown or malformed tool call, for every configuration, so the model can
  correct itself. The client converts these two 400s into that ordinary tool call (the
  provider's `failed_generation`; unparseable text becomes `invalid_tool_call` with a parse
  error) and keeps the original error in the recording under `harness_normalized`. Replay
  reads the same normalized body. Usage is not reported for refused generations, so token
  counts are slightly low for runs containing them.
- **Shared limits.** Request spacing and token pacing are shared by every client for the
  same provider and model, because the provider counts them per account, not per client.

Daily-token or daily-request 429s stop collection as infrastructure (`quota_exhausted`),
exactly as before.

### Correction on the first collection day

The first 16 recorded runs (all T01 cells and seven T02 cells, repeat 0) were collected
before the malformed-generation handling existed. Five T02 runs ended as fatal
`http_error` 400s that another provider would have returned to the harness. Those
recordings are tied to the old execution digest and no longer count; the cells are
collected again with the corrected client. Nothing from them is reported.

## Resizing T04 and T05 before collection

A pre-collection smoke run of T05 at full context sent ten successful requests that grew
from about 450 to 7,300 prompt tokens before the eleventh was refused. With the original
fixtures, full history on T04/T05 would have been refused by the provider in almost every
run, so the context comparison would have measured Groq's limit rather than the strategies.
Both tasks were resized, before any run was certified, so that a diligent full-history run
(list the workspace, read every file once, answer) **exceeds the harness's 6,000-token
context budget** (the sliding window and compaction must act) **but stays under the
8,000-token request limit** (full history is not refused).

The sizes were estimated offline, because the day's quota was spent:

- `tests/context_fit.py` replays that full-read trajectory through the real harness with a
  scripted model and records every request body.
- Token counts use the o200k pre-tokenizer split (every pre-token is at least one BPE
  token), scaled by a linear fit to the provider-reported `prompt_tokens` of 148 recorded
  Groq requests (T01, T02, T05; `scripts/calibrate_groq_tokens.py`). On requests of 2,000+
  tokens the fit's worst under-prediction is 0.3%. Some small requests were counted up to
  730 tokens higher than predicted (identical requests differed by ~500 between runs), so
  that amount is added in full as a safety margin.
- On the old T05 fixtures the estimate puts the eleventh request at about 8,020 tokens; Groq
  refused exactly that request.

| Task | Change | Full-history peak, harness estimate | Groq estimate (worst case) |
| --- | --- | --- | --- |
| T05 | Terms boilerplate 5x -> 3x per invoice (~3.2 KB -> ~2.2 KB) | 7,231 | ~6,430 (7,180) |
| T04 | ~24 KB -> ~18 KB, 296 -> 196 lines; plain-English lines | 6,274 | ~6,180 (6,930) |

T04 could not be fixed by shortening alone. Its ISO timestamps, ids and numeric fields cost
about 1.5x more provider tokens per character than the harness's `chars / 3.5` estimate,
so any length above the 6,000 budget exceeded ~9,300 provider tokens. Its lines now use
`HH:MM` stamps and plain-English actions. The structure and answer are unchanged: the
session-to-user mapping sits at the top, the one payment ERROR near the end, answer
`u-90210`.

The generator gives each task its own random seed, so resizing one never changes the other.
T05's amounts therefore changed (total 25482.84). The checker, solution and bad solutions
were regenerated from the generator's printed values, and `harness tasks verify` passes.
`tests/test_context_task_sizes.py` guards both bounds and checks that the sliding window
really trims a full read.

The margin covers estimate error and longer model replies. It does not cover a second full
read of a large chunk: an agent that re-reads a whole T04 chunk with full history can still
hit the limit. That outcome is recorded and labelled.

## Consequences

The effective per-request budget is about 8,000 tokens. With the resized fixtures, the
context comparison measures the strategies, not the refusal. Every context result still
holds only under this provider's request-size limit, not for the model's own 131K-token
context window, and must say so.

Results apply to this model, this provider limit and this synthetic task set.

Throughput is bounded by tokens per day more than requests per day: the smoke run on the old
T05 fixtures used about 47,000 tokens, roughly a quarter of the daily allowance. Collection takes weeks of calendar
time and is resumable; it does not alter the analysis plan.
