# Measurement and publication audit

Date: 2026-12-27. Scope: the existing five knobs and ten tasks; no new knobs or tasks.
This is an engineering audit, not a claim that synthetic benchmarks prove real-world safety.

## Public-repository safety

- Inspected every local commit and reflog-reachable revision, plus the remote placeholder:
  13 commits, 321 distinct local historical blobs, two additional remote blobs, and the
  publishable working tree.
- Checked provider/service key patterns, private keys, credential assignments, database
  URLs, dotenv and sensitive filenames, employer references, private paths, and commit
  identities. Values were not printed. Database URL matches were credential-free test
  sentinels. Local dotenv values were not part of the publication scan.
- Existing local commits use GitHub noreply identities. The effective identity for a new
  commit initially inherited a work-derived address; work stopped before any commit/push.
  With explicit approval, repo-local name/email were copied from the existing public
  identity. Global Git settings were not changed.
- The unrelated remote placeholder has an academic/alumni author and GitHub bot committer;
  it is not an ancestor of the replacement branch. The first push is leased to that exact
  placeholder. No unrelated remote history may be overwritten.
- A pattern scan is not a proof that arbitrary private data cannot exist. Scan generated
  recordings again before publishing; never include headers, keys, dotenv files or databases.

## Bugs fixed before the final experiment

| Weakness | Fix | Regression coverage |
|---|---|---|
| Compaction cut each tool result to 1,500 characters before summarising, hiding invoice totals after boilerplate | Summarise all observed tool text; apply the sliding-window fallback if the resulting summary/history is still too large | `tests/test_measurement_audit.py` |
| Numeric checkers accepted signs, substrings or extra decimal digits around the expected answer | Require the requested exact answer format, or parse the complete revenue amount rather than search for a substring | `tests/test_measurement_audit.py` |
| The verifier lacked the original inline specification and could judge only a partial diff | Include the full original task message, including inline source/docstrings, without exposing the hidden checker | `tests/test_measurement_audit.py` |
| Auxiliary model calls could consume a budget and still allow another request, or leave a misleading final-answer stop | Check budgets before dispatch and after verification; preserve checker success independently of the stop reason | `tests/test_measurement_audit.py` |
| Hallucinated tool calls from a verifier/compactor had no recorded result | Record each as not executed; never execute tools that were not offered | `tests/test_measurement_audit.py` |
| Replay compared decisions/results but not the final filesystem, tool arguments or approval rationale | Compare full final-tree hashes, artifacts, arguments and decision metadata as well as request hashes and events | `tests/test_measurement_audit.py` |
| Any nonempty certification string counted, including stale code/checker results | Require the current execution fingerprint, task hash and certification stamp | `tests/test_evals.py` |
| A quota refusal could supersede a completed run before a replacement started | Check permission to start before superseding the old attempt | `tests/test_measurement_audit.py` |
| A misspelled tool or malformed ordinal could silently disable fault injection | Validate profile types, ordinals, tool names and duplicate entries | `tests/test_measurement_audit.py` |
| Unknown provider quota counts were treated as unlimited; mid-run retries could exceed a preflight estimate | Reserve requests atomically in a durable UTC-day ledger before each HTTP attempt; default cap 45 of 50, including failed requests | `tests/test_measurement_audit.py` |
| An unavailable model or authentication failure could be scored as task failure | Stop and exclude provider-configuration failures; exclude quota exhaustion in auxiliary calls too | HTTP and measurement audit tests |
| Partial cells could generate comparative verdicts, and many comparisons had no multiplicity protection | Publish no comparisons until the full matrix is certified; require Holm-adjusted Fisher evidence as well as the difference interval | `tests/test_evals.py` |

The final evaluation is a new dataset, `full-v1`: 9 configurations x 10 tasks x 3 repeats =
270 runs. The earlier eight-run targeted pilot is not reused as final-code evidence.

## Dependency review

The initial frontend lockfile had a Critical Vite development-server advisory and High
React Router / parse5 advisories. No vulnerable development server was started.

- With explicit approval, only npm's fixed release cutoff moved to 2026-12-20, preserving
  a seven-day margin on the audit date. Python's cutoff was not changed.
- Vite is pinned to the vetted 8.3.7 fix. The lockfile contains the parse5 fix.
- Unused router and DOM-test dependencies were removed rather than retained without a
  consumer. Node-based component rendering/data tests do not require a simulated browser.
- Direct packages have exact versions, a committed lockfile, maintained upstream projects
  and MIT or Apache-2.0 licenses. `npm ci` and `npm audit --audit-level=moderate` pass with
  zero reported vulnerabilities.
- An OSV query of the 27 Python lockfile packages identified one Moderate OpenTelemetry
  API advisory, GHSA-mf5v-w3w3-f6cg. It is tracked here, not suppressed or described as a
  clean Python dependency scan. The public deliverable is static: it does not run FastAPI
  or process incoming trace-context headers. Do not expose the API publicly without
  resolving/reviewing that dependency separately. The fix is 1.45.2, published 2026-10-29,
  outside the unchanged Python release cutoff; no cutoff bypass or vulnerability allowlist
  was added.

## Availability check before collection

The original NVIDIA catalog entry had an unavailable endpoint. Its one HTTP 404 attempt
was excluded, leaving zero final observations. ADR-0014 records the common-model replacement
and healthy free tool probe before any task-success evidence was collected. All nine
configurations use the same replacement model; the failed attempt and probe are not results.

That replacement's shared free endpoint was then rate-limited upstream on two consecutive
attempts (both excluded). ADR-0015 moves all nine configurations to `openai/gpt-oss-120b`
on Groq's free plan, still before any certified observation. Groq handling is identical for
every configuration: a separate 95-of-100 daily request ledger, pacing on the provider's
token-window headers, redaction of provider organization/account identifiers, and a
distinct `request_too_large` outcome for HTTP 413 refusals of requests over 8,000 tokens.
Pre-collection smoke runs (not part of `full-v1`) passed T01, reproduced the T05 full-context
refusal at the eleventh request, and replayed both recordings identically offline.

On the first collection day, 5 of 7 T02 runs ended on Groq HTTP 400 `tool_use_failed` /
`output_parse_failed`: the provider refused malformed model output that the harness would
otherwise answer as an unknown or malformed tool call. That made a provider validation
quirk look like a fatal model error in every configuration. The client now converts those
two 400s into the ordinary malformed/unknown tool call (original error kept in the
recording). The 16 runs from that day are bound to the old execution digest and are not
counted (ADR-0015).

## What the experiment can and cannot measure

- **Success is checker-only.** A final answer can fail; a run that exhausts a budget can
  still pass if its resulting workspace satisfies the checker. Show both facts.
- **Checkers are finite tests.** Golden/bad overlays and adversarial answer-format tests
  establish specific properties, not complete semantic correctness against malicious code.
- **Permissions use an oracle-like simulated approver.** Its path rules encode task
  policy. This measures enforcement with that policy, not human judgment quality.
- **Context is not equalized model capacity.** Full history is untrimmed; window and
  compaction target an estimated 6,000-token message budget. Head messages plus one atomic
  call/result unit may exceed that target. Tool schemas and summarizer inputs also cost
  tokens. Do not describe the target as a hard context limit for every strategy.
  Separately, Groq's free plan refuses any single request above 8,000 tokens. T04/T05 were
  resized before collection so that a full read exceeds the 6,000 budget but stays under the
  limit; the sizing is an offline estimate (ADR-0015), not a guarantee. A run that grows
  further ends with `request_too_large`. That is a provider limit, not the model's context
  window, and context findings apply only under it.
- **Latency includes provider pacing.** Model time includes request spacing and waits for
  the per-minute token window; do not read it as model speed.
- **Faults are synthetic and ordinal.** T08 fails the first two attempted test executions;
  T09 fails model attempts two and three. Retrying consumes those ordinals. A one-call
  strategy can avoid an ordinal fault without solving the task. Report injected counts.
- **The guard is confinement, not isolation.** Python audit hooks do not make arbitrary
  hostile code safe. Fixtures are synthetic; the static site executes no harness code.
- **Free-provider errors and drift remain confounds.** Record provider/model/time. Quota,
  rate exhaustion and configuration errors are excluded, not counted as task failures.
  The local request ledger cannot observe unrelated external clients spending the same key.
- **N=3 is a low-power pilot.** Wilson/Newcombe intervals are unadjusted 95% intervals.
  Two-sided Fisher p is 0.10 even for 3/3 versus 0/3; Holm adjustment over the planned
  task-level comparisons is more conservative. "No clear difference" is not equivalence.
- **Cost is not a price quote.** Report tokens and a fixed assumed input/output price
  normalization. Actual provider-reported spend is separate. Cost and failure-type deltas
  are descriptive; the sample is too small for strong claims about their distributions.
- **Seeds are not paired.** Each configuration gets a derived seed; providers need not
  honour it deterministically. Replays test the harness, not fresh model reproducibility.

## Verification commands

```bash
uv run ruff check .
uv run pytest
uv run harness tasks verify
uv run harness scan-secrets --staged --history
cd web
npm ci
npm audit --audit-level=moderate
npm test
npm run build:static
```

Live inference is separate and quota-bearing. Use the pinned-worktree resume script;
never start live runs while editing the execution source that they import.
