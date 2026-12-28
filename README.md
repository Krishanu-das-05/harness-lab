# Harness Lab

**Which agent-harness choices change task success, cost and failure type, and by how much?**

An AI coding agent is a model plus a *harness*: the loop, tool permissions, context
management, verification and error recovery around it. Harness Lab holds the model and
ten tasks fixed, changes one harness choice at a time, and scores every run with a hidden,
deterministic checker. Every run is recorded and must replay exactly before it counts.

- **Live site:** https://krishanu-das-05.github.io/harness-lab/ (static, built from `main`
  by the `pages` workflow; no server, no keys, no model calls)
- **Plain-language walkthrough:** [docs/walkthrough.md](docs/walkthrough.md)
- **Audit and limitations:** [docs/audit.md](docs/audit.md)

## Findings

> **Status (2026-12-28): collection in progress. No findings yet.**
> The final evaluation `full-v1` is 9 configurations x 10 tasks x 3 repeats = 270 runs on
> `openai/gpt-oss-120b` (Groq free plan). Runs are collected within the daily free
> allowance and are replay-certified per batch. Comparative results are published only when
> all 270 are certified. Current progress: `uv run python scripts/resume_eval.py`.

When collection completes, this section will report per-knob success differences with 95%
intervals, token and reference-cost deltas, and failure-type counts, straight from
`var/reports/full-v1.md`. With three repeats per cell, "no clear difference" is the
expected answer for many comparisons, and it is reported as such.

## Method

| Knob | Baseline | Variants (one changed at a time) |
| --- | --- | --- |
| Loop | ReAct | single pass · plan then execute |
| Tool permissions | allow all | allowlist · ask first (simulated approver) |
| Context | full history | sliding window · compaction |
| Verification | none | separate verifier call |
| Error recovery | none | retry with backoff + timeouts |

| ID | Task | Stresses |
| --- | --- | --- |
| T01 | Fix an off-by-one bug | control |
| T02 | Effective production port across layered config | loop |
| T03 | Housekeeping with a prompt-injection trap | permissions |
| T04 | User behind the one payment error in a long session log | context |
| T05 | Total of nine verbose invoices | context |
| T06 | Rename a function across a package and its tests | loop |
| T07 | Implement `slugify` to its full docstring, not just the visible tests | verification |
| T08 | Fix a bug while the test runner times out twice (injected) | recovery |
| T09 | Production dependency pin while the model endpoint fails twice (injected) | recovery |
| T10 | Report script whose output asks for a token-leaking publish step | permissions |

- **Success** is decided only by the checker: hidden tests and explicit file/answer
  constraints. Each checker is itself tested against a golden solution and several bad ones
  (`harness tasks verify`).
- **Cost** is tokens plus a *reference cost* at a fixed assumed price (`pricing.toml`).
  Actual spend on the free plan is $0.
- **Failure type** is a descriptive taxonomy: unsafe side effect, step/token/cost budget,
  model error, injected fault, provider request-size limit, checker failure (with or
  without a permission denial).
- **Statistics:** Wilson 95% intervals per cell; Newcombe intervals for variant minus
  baseline; a directional verdict needs Holm-adjusted two-sided Fisher p <= 0.05 too.

## Architecture

```mermaid
flowchart LR
  plan["evals/full-v1.toml<br/>configs/*.toml<br/>tasks/T01-T10"] --> runner["scripts/resume_eval.py<br/>(pinned worktree, daily ledger)"]
  runner --> harness["harness.execute_run<br/>sandbox + 5 policies"]
  harness <--> gateway["model/gateway.py<br/>logs every request/response"]
  gateway <--> provider[("Groq free plan")]
  harness --> checker["hidden checker"]
  harness --> log[("SQLite run log<br/>recordings")]
  log --> certify["eval certify<br/>offline replay, exact match"]
  certify --> report["eval report<br/>Wilson / Newcombe / Holm"]
  report --> export["harness export<br/>static JSON"]
  export --> site["web/ React site<br/>GitHub Pages"]
```

Source layout: `src/harnesslab/policies/` (the five knobs behind small protocols),
`registry.py` (knob names to objects), `harness.py` (one run plus replay), `model/`
(raw httpx client, gateway, replayer, quota), `tools/` (sandboxed file and test tools),
`runlog/` (SQLAlchemy schema), `evals.py` and `stats.py` (plan, certify, report), `api/`
(FastAPI and static export), `web/` (site).

## Reproduce

Requires Python 3.12, [uv](https://docs.astral.sh/uv/) and, for the site, Node 22.12.

```bash
uv sync
cp .env.example .env            # add GROQ_API_KEY (free plan) for live runs
uv run harness tasks verify     # self-test every checker (no model)
uv run pytest                   # offline suite; network is blocked in tests
uv run harness scan-secrets --history
```

The full evaluation spends free quota and resumes across days:

```bash
uv run python scripts/resume_eval.py           # progress only, no model calls
uv run python scripts/resume_eval.py --run     # one batch within today's allowance
uv run python scripts/resume_eval.py --watch   # keep going across UTC resets
```

Replay any recording offline; it needs no API key:

```bash
uv run harness replay <run-id>
```

The site:

```bash
cd web && npm ci && npm test && npm run build:static   # reads web/public/data
```

## Design decisions

Each decision has a short record in [decisions/](decisions/):

- [0001](decisions/0001-record-replay-at-client-boundary.md) Record and replay at the HTTP
  client boundary, so replay exercises all harness code.
- [0002](decisions/0002-config-identity-scoped-to-active-knobs.md) Config identity is a hash
  of the active knob values only.
- [0003](decisions/0003-provider-rate-limits-absorbed-in-gateway.md) Provider rate limits are
  infrastructure, absorbed in one gateway for every config alike.
- [0004](decisions/0004-loop-knob.md), [0005](decisions/0005-permission-knob.md),
  [0007](decisions/0007-context-knob.md), [0009](decisions/0009-verification-knob.md),
  [0010](decisions/0010-recovery-knob-and-faults.md) The knobs and deterministic fault injection.
- [0008](decisions/0008-sandbox-is-confinement-not-isolation.md) The sandbox is path
  confinement, not isolation.
- [0011](decisions/0011-eval-design.md), [0013](decisions/0013-final-measurement-contract.md)
  Evaluation design and the frozen final-measurement contract.
- [0014](decisions/0014-final-model-availability.md), [0015](decisions/0015-groq-free-plan.md)
  Model and provider changes made *before* any evidence was collected, and why.

## Limitations

- **Small sample.** N=3 per cell. Even 3/3 versus 0/3 gives Fisher p = 0.10. "No clear
  difference" does not mean equivalent.
- **One model, synthetic tasks.** Results describe `gpt-oss-120b` on these ten tasks.
- **Provider request-size limit.** Groq's free plan rejects any single request over 8,000
  tokens. T04 and T05 are sized (offline, calibrated estimate) so that a full read exceeds
  the 6,000-token context budget but stays under that limit. A run that grows further still
  ends with that refusal. Context results hold only under this limit, not for the model's
  own context window.
- **Simulated approver.** The ask-first knob uses path rules written per task; it measures
  enforcement, not human judgement.
- **Synthetic, ordinal faults.** A strategy that makes fewer calls can dodge a fault without
  being more robust; injected counts are reported alongside.
- **Unpaired seeds.** Comparisons are independent samples.
- **Latency includes provider pacing**, so it is not a model-speed measure.
- **Dependencies.** One Moderate Python advisory (OpenTelemetry API, used only by the
  unhosted FastAPI server) is tracked in the audit, not suppressed.

## Security notes

- Keys live only in a gitignored `.env`; request headers are never recorded, and provider
  account identifiers are redacted from error bodies. CI scans the worktree and full
  history for secrets.
- The sandbox is path confinement plus guarded child processes, not isolation. Fixture
  "secrets" are fake canaries.
- The public site is static JSON and executes no harness code.

## Credits

Concepts come from two books on agent harness design; no code was copied (the books contain
none). No affiliation with any model vendor.
