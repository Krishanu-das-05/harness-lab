# Harness Lab

The same set of tasks runs through different coded **agent harnesses** — the layer around the
model: loop, tool permissions, context management, verification and error recovery — and the
results are compared with deterministic evals. Every variant is implemented from scratch.

> **Status (2026-12-27): execution audit in progress; final evaluation not complete.**
> All five knobs, ten tasks and the API exist. The final `full-v1` plan has 270 runs
> (all nine configurations on all ten tasks, three repeats). The old eight-run pilot
> is not final-code evidence. No comparative conclusions are available yet.

| Area | Status |
|---|---|
| Run log (SQLite, Postgres-compatible) | done |
| Model client, record + replay with divergence detection | done |
| ReAct loop, allow-all permissions, full-history context with harness token budget | done |
| Tools + sandbox (path confinement, guarded child processes) | done |
| Tasks T01–T03 with deterministic, self-tested checkers | done |
| `harness run --eval --repeats --resume` (resumable series + quota guard) | done |
| Single-pass / plan-then-execute loops, allowlist / ask-first permissions | done |
| Sliding window / compaction, verifier, retry + timeouts, fault injection | done |
| Tasks T04–T10 (two per knob) with self-tested checkers | done |
| Free-model probe ([decisions/0006](decisions/0006-primary-model.md)) | done |
| Eval runner: plan / run / certify / report with Wilson + Newcombe intervals | done |
| Full-matrix live runs (270 runs, <=50 requests/day) | pending final execution freeze |
| FastAPI read API + live run stream | implemented |
| React UI (results matrix, run timeline, replay player), static hosting | in progress |
| "Ask the Lab" assistant and Groq live demo | backend implemented; not hosted |

## The five knobs

| Knob | Values |
|---|---|
| Loop | single-pass · plan-then-execute · ReAct |
| Tool permissions | allow-all · allowlist · ask-first |
| Context | full history · sliding window · compaction (against a harness-enforced token budget) |
| Verification | none · separate verifier step |
| Error recovery | none · retry with backoff + timeouts |

A config is five policy names + parameters + model + prompt version, identified by a hash
(`config_id`). The baseline is a naive agent: `react / allow_all / full / none / none`.
Each file in `configs/` other than the baseline changes exactly one knob. Parameters and
prompt files that only one knob value uses count toward `config_id` only when that value is
active ([decisions/0002](decisions/0002-config-identity-scoped-to-active-knobs.md)).

## Quick start

Requires Python 3.12 and [uv](https://docs.astral.sh/uv/).

```bash
uv sync
cp .env.example .env          # add OPENROUTER_API_KEY (free tier is enough)
uv run harness doctor         # TLS, keys, pinned model, quota, run log
uv run harness tasks verify   # self-test every checker (no model needed)
uv run pytest                 # offline test suite (network is blocked in tests)
```

Live runs (spend free-tier quota; 50 requests/day without credits):

```bash
uv run harness run --task T01 --eval v1 --repeats 3      # resumable; skips finished repeats
uv run harness runs --eval v1
uv run harness show <run-id>                             # step-by-step timeline
uv run harness replay <run-id>                           # re-run without calling the model
```

`replay` needs no API key: model responses come from the run log, tools are re-executed, and
any difference is reported as a divergence.

Evals ([decisions/0011](decisions/0011-eval-design.md)):

```bash
uv run harness eval plan       # cells, progress, quota estimate (no model calls)
uv run harness eval run        # live; resumable, round-robin repeats, quota guard
uv run harness eval certify    # replay every recorded run with the current code
uv run harness eval report     # var/reports/v1.md + .json (certified runs only)
```

## How record/replay stays honest

- Every model call goes through one gateway that logs the request body (never headers), the raw
  response, failures and rate-limit waits.
- Tool output is normalized (`/work` paths, POSIX separators, no timings) so it is identical
  across machines.
- Replay refuses to run if prompts, config or the task fixture changed (hashes differ).
- Details: [decisions/0001](decisions/0001-record-replay-at-client-boundary.md).

## Security notes

- Keys live only in a gitignored `.env`; tests fail if a key pattern or disabled TLS
  verification appears in the repo.
- The sandbox is **path confinement, not isolation**: file tools cannot leave `/work`, and
  child processes run with a scrubbed environment, a timeout and a best-effort audit hook that
  blocks outside file access, network and subprocesses. Tasks are synthetic.
- All inference uses free endpoints; a guard refuses any non-`:free` OpenRouter model.

## Tasks

| ID | Task | Stresses |
|---|---|---|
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

Each task has a hidden checker outside the sandbox, a golden solution and several bad
solutions; `harness tasks verify` proves golden passes and every bad solution fails.

## Limitations (so far)

- No results yet. When they exist they will be pilot-scale (N=3, one free model) and labelled
  "inconclusive" wherever the confidence interval allows no claim.
- Free-endpoint latency mostly measures provider queueing, not the harness.

## Credits

Concepts come from two books on agent harness design; no code was copied (the books contain
none). No affiliation with any model vendor.
