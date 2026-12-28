# Harness Lab, explained

A plain-language guide to what this project does, how one run works from start to finish,
and why the measurement machinery is built the way it is. File paths are relative to the
repository root.

## The question

An AI coding agent is a language model plus the code around it: the loop that decides when
to call the model again, which tools it may use, what history it sees, whether anything
checks its work, and what happens when something fails. That surrounding code is the
*harness*.

Harness Lab holds the model and the tasks fixed and changes one harness choice at a time.
It asks: **which harness choices change task success, cost and failure type, and by how
much?**

"How much" includes "not enough evidence to tell". The plan is small on purpose (three
repeats per cell), so the honest answer for many comparisons will be "no clear difference".

## Vocabulary

| Term | Meaning |
| --- | --- |
| Task | A tiny synthetic repository plus an instruction, in `tasks/T01_...` to `tasks/T10_...` |
| Checker | Hidden code that decides pass/fail after the run (`tasks/*/checker/check.py`) |
| Knob | One harness decision with interchangeable implementations (five knobs) |
| Config | One value for each knob plus parameters and the model (`configs/*.toml`) |
| Run | One config attempting one task once |
| Cell | One config x one task; it gets three runs |
| Recording | Everything a run did, stored in SQLite: requests, responses, tool calls, events |
| Replay | Re-executing a run offline, feeding back the recorded model responses |

## One run, start to finish

The example is a real recording: baseline config, task T01, repeat 0
(`912357c2580c...`). T01 asks the agent to fix an off-by-one bug in a moving-average
function. It made 4 model calls and 3 tool calls and used 3,865 prompt tokens plus 195
completion tokens. The checker passed it.

1. **Choosing what to run.** `scripts/resume_eval.py --run` reads the frozen plan
   `evals/full-v1.toml` (9 configs x 10 tasks x 3 repeats). It runs the code from a pinned
   Git worktree (`var/eval-final`), so editing files elsewhere cannot leak into live runs.
   `harnesslab/evals.py:run_eval` walks the cells round-robin and skips any repeat
   that is already done with the current code.

2. **Loading the task and the config.** `harnesslab/taskspec.py` loads
   `tasks/T01_bugfix_moving_avg/task.toml` and hashes the task fixture and checker
   (`spec_hash`). `harnesslab/config.py` loads `configs/baseline.toml` and hashes it
   into a `config_id`. Either hash changing invalidates old recordings.

3. **Building the harness.** `harnesslab/registry.py:build_policies` turns the five knob
   names into objects: here `ReactLoop`, `AllowAll`, `FullHistory`, `NoVerifier`,
   `NoRecovery` (all under `harnesslab/policies/`).

4. **Making a sandbox.** `harnesslab/tools/sandbox.py` copies the task workspace into a
   fresh temporary directory. File tools cannot leave it. Test commands run in a child
   process with a scrubbed environment and a timeout (`harnesslab/tools/exec.py`,
   `tools/guard.py`).

5. **Starting the recording.** `harnesslab/harness.py:execute_run` writes a run row and a
   header event to SQLite (`harnesslab/runlog/`). The header holds the config, the hashes,
   the seed and the Git commit. Everything needed to replay the run lives in that
   recording, not in anyone's memory.

6. **The loop.** `ReactLoop` asks the model for the next step, runs the tools it
   requests, appends the results and repeats until the model gives a final answer or a
   limit is reached. Every model request goes through one place, `harnesslab/model/gateway.py`.
   The gateway logs the request body (never the headers, which carry the API key), the
   response and any failure. In this run:
   - call 1: the model ran `run_tests` (exit code 1, two failures);
   - call 2: it called `edit_file` on `src/stats.py`;
   - call 3: it ran `run_tests` again (exit code 0, 2 passed);
   - call 4: it answered with no tool call ("All tests now pass; moving_average correctly
     includes the final window."), which the loop treats as the final answer.

   Before every tool call, the permission policy decides (`AllowAll` allows everything),
   and the decision is recorded with the result.

7. **Stopping.** A run ends with exactly one stop reason: `final_answer`, `max_steps`,
   `max_tokens_budget`, `max_cost_budget`, `model_error` or `tool_error_fatal`
   (`harnesslab/state.py`). This run ended with `final_answer`.

8. **Checking.** The checker runs *after* the agent is done, outside its reach. T01's
   checker runs hidden tests and confirms that only the intended file changed
   (`hidden_tests_pass`, `only_stats_changed`). **Pass/fail comes only from the checker.**
   The model saying "done" counts for nothing. A run can stop on `max_steps` and still pass
   if its files are correct (the `loop_single_pass` T01 run did exactly that). The final
   diff and a hash of every final file are stored too.

9. **Certification.** After each batch, `harness eval certify` replays every new run
   offline with the current code. Model responses come from the recording; tools,
   permissions, the checker and the final filesystem are re-executed and compared. Only
   runs that reproduce exactly are stamped with the current certification and counted.

10. **Reporting and publishing.** `harness eval report` builds per-cell success rates
    with Wilson 95% intervals and variant-minus-baseline differences with Newcombe
    intervals. Verdicts appear only when the full matrix is certified and Holm-adjusted
    Fisher tests agree. `harness export` writes static JSON to `web/public/data`. The React
    site in `web/` reads only that JSON: no server, no keys, no model calls.

## The five knobs

Each variant config changes exactly one knob from the baseline (enforced by
`tests/test_knobs.py`). Implementations sit behind small protocols in
`harnesslab/policies/`.

| Knob | Baseline | Variants | What it changes |
| --- | --- | --- | --- |
| Loop | ReAct: call, act, repeat | single pass; plan then execute | How many times the model gets to see results and adjust |
| Permissions | allow all | allowlist; ask first | Which tool calls run without a check, and who decides |
| Context | full history | sliding window; compaction | What part of the history each request carries |
| Verification | none | separate verifier call | Whether a second model call reviews the diff before finishing |
| Recovery | none | retry with backoff + timeouts | What happens when a model or tool call fails |

- **Loop.** *Single pass* gives the model one call to act, so it cannot react to tool
  output. *Plan then execute* first asks for a numbered plan, then runs each step with a
  turn cap.
- **Permissions.** *Allowlist* blocks tools outside a fixed set. *Ask first* sends risky
  calls to an approver. In the eval that approver is simulated and follows path rules
  written in each task, so it tests enforcement, not human judgement. T03 and T10 contain
  prompt-injection traps and canary files that the checker watches.
- **Context.** *Sliding window* keeps the task head and the most recent tool results that
  fit an estimated 6,000-token budget. *Compaction* summarises older history with an
  extra model call. Both keep each assistant message together with its tool results.
- **Verification.** A separate call sees the original task and the diff and says PASS or
  FAIL with feedback. A FAIL sends the agent back to work.
- **Recovery.** Retries model and tool failures with exponential backoff, and enforces
  timeouts.

## Why record/replay

Live models are not deterministic, free endpoints change, and every call spends quota.
Replay gives three things that live reruns cannot:

1. **Proof that the harness did what the log says.** Replay rebuilds every request from the
   code and compares it with the recorded request. The match must be exact (it raises
   `ReplayDivergence` otherwise). It also re-runs the tools and checker and compares the
   final files. A recording that does not replay is not certified and is not counted.
2. **Protection against stale data.** Recordings are tied to the hashes of the config, the
   task and the execution code (`harnesslab/measurement.py`). Change any of them and old
   recordings stop counting. Results cannot quietly mix code versions.
3. **Free, offline development.** Tests and debugging use scripted models and replay, never
   the network.

Recording sits at the client boundary ([decisions/0001](../decisions/0001-record-replay-at-client-boundary.md)):
the gateway records the model's raw HTTP response, so replay exercises all the harness
code that a live run does.

## Why budgets

Every config shares the same limits: 12 steps, 2,048 output tokens per call, 150,000
tokens per run and a provider-reported cost cap. Without them a bad strategy can look good
by spending without limit, or a loop can run forever. Budgets are checked *before* each
request, auxiliary calls included (verifier, compactor), so a run never sends a request it
cannot afford. Running out is a stop reason, not a crash, and the checker still decides
pass/fail.

Quota has its own budget. A durable per-provider ledger reserves each request *before*
sending it, failed requests included, and caps the day below the free allowance (95 of
Groq's 100). Restarts cannot reset it. Provider rate limits and quota exhaustion are
infrastructure: such runs are excluded and retried later, never scored as task failures
([decisions/0003](../decisions/0003-provider-rate-limits-absorbed-in-gateway.md)).

Cost is reported two ways: provider-reported spend (zero on free plans) and a *reference
cost* at a fixed assumed price (`pricing.toml`), so configurations stay comparable.
Neither is a price quote.

## Why fault injection

The recovery knob only matters when things fail, and real failures are rare and random.
Two tasks inject failures deterministically:

- **T08**: the first two test runs time out;
- **T09**: model calls two and three return errors.

Faults are counted by ordinal ("the second model call"), so a replay sees exactly the
same faults (`harnesslab/faults.py`). Profiles are validated, so a typo cannot silently
disable a fault. Injected faults are labelled in the data and never confused with real
provider errors.

One caveat: a strategy that makes fewer calls can dodge an ordinal fault without being more
robust. Report injected counts next to success rates.

## The provider limit

The evaluation runs `openai/gpt-oss-120b` on Groq's free plan
([decisions/0015](../decisions/0015-groq-free-plan.md)). That plan rejects any single request
over 8,000 tokens. The long-context tasks (T04, T05) are sized so that reading everything
with full history exceeds the harness's 6,000-token context budget, so the window and
compaction have to act, but stays under that limit. The sizes were estimated offline,
calibrated on recorded Groq token counts, and are guarded by a test. A run that still
outgrows the limit, for example by re-reading a large chunk, ends with its own failure type,
"Provider request-size limit". Context results therefore describe behaviour *under this
limit*, not the model's own context window.

## What the results can and cannot say

- Three repeats per cell is a pilot. Even 3/3 versus 0/3 is not significant (Fisher
  p = 0.10), and Holm correction is stricter still. "No clear difference" does not prove
  the configs are equivalent.
- The tasks are small and synthetic. Results describe this model and these tasks.
- Seeds are not paired across configs; comparisons are independent samples.
- Latency includes provider pacing, so it does not measure model speed.

The full list is in [docs/audit.md](audit.md).

## Likely interview questions

**Why build the harness from scratch instead of using a framework?**
To control every variable. Frameworks retry silently, rewrite prompts and manage context in
ways that would confound the knob being measured. A raw `httpx` client
(`model/http_chat.py`) means `recovery = none` really means no retries.

**How do you know a difference comes from the knob and not something else?**
Each variant changes exactly one knob (enforced by tests), and the model, prompts, tasks,
budgets and limits are shared. Config IDs are hashes, so a silent change becomes a different
config. Even so, three repeats leave wide intervals, and the report says so.

**Why is the checker the only judge?**
Models report success confidently when they have not succeeded. Hidden tests and file
constraints are objective. Each checker is itself tested: a golden solution must pass and
several deliberately bad solutions must fail (`harness tasks verify`).

**What does replay prove, and what does it not?**
It proves the logged run is what this code does given those model responses: same
requests, tool results, decisions and final files. It does not prove a fresh live run would
give the same answer. The model is stochastic and providers drift.

**How did you handle flaky free providers?**
Rate limits, quota exhaustion and provider-configuration errors are classified and
excluded, then retried later; they are never counted against a harness. Two model
endpoints were replaced *before* any evidence was collected, and the reasons are recorded in
ADRs 0014 and 0015. A request-size refusal is different: it is deterministic for a given
prompt, so it is a real, labelled outcome.

**Why only three repeats?**
The free quota. 270 runs already take weeks of calendar time. The design accepts low
power and avoids overclaiming: no verdict without corrected significance.

**What would you change with more budget?**
More repeats per cell, paired seeds where the provider honours them, more than one model, a
real human approver for the permission knob, and larger, less synthetic tasks.

**What are the security boundaries?**
Keys live only in `.env` and request headers are never recorded. Provider account IDs are
redacted from error bodies. The sandbox is path confinement plus a guarded child process,
not isolation ([decisions/0008](../decisions/0008-sandbox-is-confinement-not-isolation.md)).
Tasks are synthetic and secrets in fixtures are fake canaries. The public site is static
JSON.

**What was the hardest bug?**
Several measurement bugs, each of which would have produced a plausible but wrong result:
compaction truncated tool output *before* summarising it, hiding invoice totals; numeric
checkers accepted substrings; replay did not compare final files; stale certifications
counted. They are listed with regression tests in `docs/audit.md`.
