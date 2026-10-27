# 0006. Primary eval model: nvidia/nemotron-3-ultra-550b-a55b:free
Status: Accepted      Date: 2026-10-27

## Context
The provisional model (`nvidia/nemotron-3-super-120b-a12b:free`) was delisted from
OpenRouter. Evals need a free, tool-calling model that will not expire before the eval ends
(late November). No credits are bought, so the budget is 50 free requests/day.

## Decision
Pin `nvidia/nemotron-3-ultra-550b-a55b:free` in every config. Fallback if it is delisted or
persistently rate-limited: `cohere/north-mini-code:free` (would need a new eval id, because
the model is part of `config_id`).

Probe (`harness probe`, 2026-10-27, 2 requests/model; `var/probes/`):

| Model | Native tool call | Valid args | Uses tool result | Latency 1 / 2 |
|---|---|---|---|---|
| nvidia/nemotron-3-ultra-550b-a55b:free | yes | yes | yes | 1.7 s / 10.7 s |
| cohere/north-mini-code:free | yes | yes | yes | 1.2 s / 3.6 s |
| google/gemma-4-31b-it:free | - | - | - | rate limited |
| thinkingmachines/inkling:free | - | - | - | refused (agentic apps only) |

## Alternatives
- cohere/north-mini-code: faster, but a small code-specialised model; kept as fallback.
- Models with an expiration date before December (poolside laguna-*): excluded.

## Consequences
- \+ Same family as the provisional pick; 1M context leaves room for context-knob tasks.
- − Slower second turn; free-endpoint latency mostly measures queueing (see README).
- − A single model: results do not generalise across models.

## Evidence
`var/probes/probe-20261027T132936Z.json`; `harness doctor` all green after re-pinning.

## Revisit when
The model is delisted, gets an expiration date before the eval ends, or doctor reports
`tools=False`.
