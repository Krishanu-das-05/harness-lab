# 0011. Eval design: targeted cells, round-robin repeats, certified-only results
Status: Accepted      Date: 2026-10-27

## Context
No credits are bought: 50 free requests/day. A full factorial (9 configs x 10 tasks x 3
repeats = 270 runs, ~1,200 requests at the observed ~4.5 calls/run) would take weeks. Results
must stay honest at small N and survive code changes.

## Decision
- **Targeted plan** (`evals/v1.toml`): the baseline runs all ten tasks; each variant (baseline
  + exactly one knob changed, same model) runs only the two tasks that stress its knob.
  26 cells x 3 repeats = 78 runs. `plan_cells` rejects variants that change more than one
  knob or the model.
- **Round-robin repeats**: repeat 0 of every cell, then repeat 1, ... so a quota stop leaves
  a balanced partial eval. `harness eval run` resumes; infra failures (429/quota) are rerun.
- **Certification**: `harness eval certify` replays every counted run with the current code;
  only identical replays get `certified_version`. Reports count certified runs by default.
- **Statistics**: Wilson 95% interval per cell; Newcombe hybrid-score interval for
  variant-minus-baseline on the same task, plus Fisher's exact p. A verdict is "better" or
  "worse" only when the interval excludes 0, otherwise "inconclusive" (at N=3 only 3/3 vs
  0/3 is conclusive). Steps, tokens, notional cost, model time, retries, denials and
  approvals are reported alongside, without significance claims.

## Alternatives
- Full factorial: unaffordable on the free tier.
- Per-variant control task (T01) for every variant: +24 runs for a check the baseline makes.
- Bootstrap intervals: unstable at N=3.

## Consequences
- \+ ~6-7 days of free quota for the whole eval; partial results are always balanced.
- − Cross-task effects of a knob (e.g. allowlist on T06) are not measured.
- − Most pass-rate comparisons will be inconclusive; the cost/steps deltas carry the story.

## Evidence
`tests/test_evals.py`; `harness eval plan` shows progress and the quota estimate.

## Revisit when
Credits become available (then run the factorial) or a second model is added.
