# 0002. Config identity covers only what the active knobs use
Status: Accepted      Date: 2026-10-27

## Context
`config_id` hashed every param and every prompt file of the prompt version. Knob values land
one by one (Oct 31, Nov 7, Nov 14), each bringing parameters and prompt files. Adding them
would have changed the baseline's `config_id` and `prompts_digest`, so replay would refuse
every baseline recording, which costs free quota to re-record.

## Decision
Knob-specific params (`KNOB_PARAMS`) and prompt files (`KNOB_PROMPTS`) in `config.py` count
toward `config_id` / `prompts_digest` only while their knob value is active. Shared params and
any prompt file not claimed by a knob always count. The recording header still stores the
full params, so a config can always be rebuilt exactly.

## Alternatives
- Declare every future param and prompt up front ("freeze v1"): forces guessing designs for
  knobs that do not exist yet; any later tweak still invalidates the baseline.
- Bump the prompt version for every knob: invalidates everything each time.

## Consequences
- \+ New knob values never invalidate recordings of configs that do not use them.
- − A param wrongly left out of `KNOB_PARAMS` scoping could change behaviour without changing
  the id; replay still catches it as a divergence (tools re-run, requests are hashed).
- − Adding a new shared prompt file still changes every config's id (conservative default).

## Evidence
`tests/test_knobs.py::test_knob_params_only_count_when_their_knob_is_active`,
`test_knob_prompts_only_count_when_their_knob_is_active`.

## Revisit when
A knob needs to change a shared prompt (then bump the prompt version instead).
