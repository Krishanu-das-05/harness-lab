# Notes for coding agents

## Commands (run from the repo root)
- Install: `uv sync` (dependency versions are pinned; `exclude-newer` enforces a 7-day release age)
- Lint: `uv run ruff check .`
- Tests (offline; network is blocked): `uv run pytest`
- Checker self-tests: `uv run harness tasks verify`
- Environment check: `uv run harness doctor`

## Rules
- Development uses scripted models (`harnesslab.model.scripted`) and replay only. Live calls
  spend the 50/day free quota and are reserved for probes and evals.
- Never disable TLS verification; never log or record request headers; keys only in `.env`.
- Changing anything in `src/harnesslab/prompts/` or a task's `workspace/`/`checker/` changes
  `config_id`/`spec_hash` and invalidates recorded runs for replay. Between Oct 24 and Nov 1 do
  not touch ReAct, the tools or prompts (baseline runs accumulate); add new classes instead.
- New knob values go behind the existing Protocols in `src/harnesslab/policies/` and are wired
  in `src/harnesslab/registry.py`.
- Every new task needs `solution/` and at least one `bad_solutions/*` overlay
  (`_answer.txt`, `_delete.txt` supported) and must pass `harness tasks verify`.
- Windows: keep the repo outside OneDrive; PowerShell may report exit code 1 when piping
  `2>&1` from native tools even on success.
