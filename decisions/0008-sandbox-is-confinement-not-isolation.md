# 0008. The sandbox is path confinement, not isolation
Status: Accepted      Date: 2026-10-27

## Context
Agents edit files and run tests/scripts. Real isolation (containers, VMs, seccomp) is not
available on Windows dev machines and would make record/replay machine-dependent. Tasks are
synthetic and written by us.

## Decision
- Each run gets a temp copy of the task workspace shown to the model as `/work`. File tools
  resolve every path inside it and reject absolute paths, `..`, drive letters, reserved
  Windows names, NUL bytes and symlink escapes.
- `run_tests` / `run_python` start a child Python with a fixed argv (no shell), a scrubbed
  environment (no API keys, no DB URL), a timeout with process-tree kill, rlimits on POSIX,
  and a best-effort audit hook (`tools/guard.py`) that blocks file access outside the
  workspace, network sockets and subprocesses.
- Tool output is normalized (paths, separators, timings) so replay is identical across OSes.
- This is **not** a security boundary against hostile code. Therefore the public demo never
  offers tasks with execution tools (ADR-0012), and the hosted API runs in a locked-down
  container.

## Alternatives
- Docker per run: unavailable on the target Windows machines; slow; breaks replay parity.
- No execution tools at all: loses T01/T06/T07/T08/T10.

## Consequences
- \+ Deterministic, cross-platform, fast.
- − A determined model-written script could still escape the audit hook; acceptable only
  because only our own synthetic tasks and our own eval runs execute code.

## Evidence
`tests/test_units.py` (path escapes), `tests/test_http_and_security.py` (guard blocks
outside reads/writes, network and subprocesses; env scrubbed; timeout kills child).

## Revisit when
Visitors may submit their own tasks, or execution tools are wanted in the public demo.
