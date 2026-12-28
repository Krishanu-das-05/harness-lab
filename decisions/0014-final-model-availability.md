# 0014. Replace a retired provider endpoint before final collection
Status: Accepted      Date: 2026-12-27

## Evidence

The pinned NVIDIA model was still listed in the public catalog, but its only free endpoint
was marked unavailable and returned a provider-side missing-function HTTP 404. Its first
attempt was correctly excluded as infrastructure failure. No final run had been certified.

Before collecting evidence, inspect fixed free models with declared tool support and an
available zero-price endpoint. Do not select models using benchmark success scores or use
a random "free router" alias that changes the underlying model.

The first healthy eligible catalog candidate, `google/gemma-4-26b-a4b-it:free`, passed a
standalone `finish(answer="42")` tool-call probe: 60 prompt tokens, 15 completion tokens,
provider-reported cost USD 0. Its advertised context length is 262,144 tokens.
The probe and failed attempt both consumed the local daily request ledger, not eval cells.

## Decision

Change only the common model in all nine existing evaluation configurations. Keep provider,
knobs, prompts, task/checker fixtures, shared budgets and three-repeat design unchanged.
Keep the dataset name `full-v1`: no task-success observations from a different model are
reused, and config IDs include the model.

Archive the unusable worktree/pin metadata without deleting its run or the quota ledger.
Start a new immutable pin from the reviewed configuration commit. Actual model/provider
identifiers and source commit remain in each recording.

## Consequences

Results apply to this particular model and synthetic task set, not all models. Catalog
listing alone is not an availability test. Provider-configuration errors must return a
nonzero CLI status so the daily runner stops for investigation instead of waiting blindly.
