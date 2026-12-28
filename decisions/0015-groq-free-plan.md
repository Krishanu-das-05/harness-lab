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

## Consequences

The effective per-request budget is about 8,000 tokens. On the long-context tasks (T04,
T05) the full-context baseline is expected to hit that limit: a pre-collection smoke run of
T05 at full context sent ten successful requests that grew from about 450 to 7,300 prompt
tokens before the eleventh was refused. The context comparison therefore measures how each
strategy behaves *under this provider's request-size limit*; it says nothing about the
model's own 131K-token context window. This must be stated wherever context results appear.

Results apply to this model, this provider limit and this synthetic task set.

Throughput is bounded by tokens per day more than requests per day: that T05 run used about
47,000 tokens, roughly a quarter of the daily allowance. Collection takes weeks of calendar
time and is resumable; it does not alter the analysis plan.
