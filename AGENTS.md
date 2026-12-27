# Notes for coding agents

## Commands (run from the repo root)
- Install: `uv sync` (dependency versions are pinned; `exclude-newer` enforces a 7-day release age)
- Lint: `uv run ruff check .`
- Tests (offline; network is blocked): `uv run pytest`
- Checker self-tests: `uv run harness tasks verify`
- Environment check: `uv run harness doctor`
- Eval progress (no quota): `uv run harness eval plan`; certify recordings: `uv run harness eval certify`
- Live runs import the working tree: run them from a pinned worktree (`git worktree add
  --detach var/live <sha>`, copy `.env`, absolute `HARNESS_DB_URL`) while editing code.
- Large T04/T05 fixtures come from `scripts/gen_task_fixtures.py` (deterministic).
- Final eval: `uv run python scripts/resume_eval.py --run`; `--watch` waits across daily UTC
  resets. Without either flag it prints progress without inference. The script pins execution
  and shares the local request ledger; never put credentials in its arguments or exports.
- Before every commit: `uv run harness scan-secrets --staged --history`

## Loop rules (enforced by tests)
- All loop state lives in `RunState` (`src/harnesslab/state.py`).
- Runs end with exactly one `StopReason`: final_answer, max_steps, max_tokens_budget,
  max_cost_budget, model_error, tool_error_fatal. Pass/fail comes only from the task checker.
- Every tool call the model requests gets one recorded result; after a stop reason the rest
  are recorded as `not executed: <reason>` (`tests/test_loop_invariants.py`).
- Messages for the next model call are built in `RunContext.prepare_messages`; context
  strategies preserve the task head and atomic assistant/tool-result groups.
- Replay is strict only: a mismatching request raises `ReplayDivergence`; replay must never use
  the network.

## Rules
- Development uses scripted models (`harnesslab.model.scripted`) and replay only. Live calls
  spend the 50/day free quota and are reserved for probes and evals.
- Never disable TLS verification; never log or record request headers; keys only in `.env`.
- Changing a shared prompt in `src/harnesslab/prompts/`, a shared param, or a task's
  `task.toml`/`workspace/`/`checker/` invalidates recorded runs for replay (header hashes
  differ). Knob-only params/prompts go in `KNOB_PARAMS`/`KNOB_PROMPTS` (`config.py`) so they
  only affect configs using that knob value (ADR-0002).
- Every knob variant config in `configs/` changes exactly one knob from `baseline.toml`
  (`tests/test_knobs.py`).
- New knob values go behind the existing Protocols in `src/harnesslab/policies/` and are wired
  in `src/harnesslab/registry.py`.
- Every new task needs `solution/` and at least one `bad_solutions/*` overlay
  (`_answer.txt`, `_delete.txt` supported) and must pass `harness tasks verify`.
- Schema changes: SQLAlchemy does not migrate; bump `SCHEMA_VERSION` and recreate the local
  `var/harnesslab.db` (ask first if it contains runs).
- Windows: keep the repo outside OneDrive; PowerShell may report exit code 1 when piping
  `2>&1` from native tools even on success.
