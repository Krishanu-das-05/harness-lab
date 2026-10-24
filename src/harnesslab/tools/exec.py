"""Execution tools: run pytest or a sandbox script in a guarded child process.

No shell, fixed argv, scrubbed environment (no API keys / DB URLs), timeout with process-tree
kill, plus rlimits on POSIX. Confinement, not isolation (ADR-008).
"""

from __future__ import annotations

import os
import signal
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from harnesslab.errors import ToolError, ToolTimeout
from harnesslab.tools.base import ToolSpec, obj
from harnesslab.tools.sandbox import Sandbox

GUARD = Path(__file__).with_name("guard.py")
MAX_SCRIPT_ARGS = 10


@dataclass
class ExecResult:
    returncode: int
    output: str
    timed_out: bool
    duration_ms: int


def scrubbed_env(tmp: Path) -> dict[str, str]:
    env = {
        "PATH": os.environ.get("PATH", ""),
        "PYTHONHASHSEED": "0",
        "PYTHONDONTWRITEBYTECODE": "1",
        "PYTHONIOENCODING": "utf-8",
        "PYTHONUTF8": "1",
        "NO_COLOR": "1",
        "TEMP": str(tmp),
        "TMP": str(tmp),
        "TMPDIR": str(tmp),
    }
    if os.name == "nt":
        env["SYSTEMROOT"] = os.environ.get("SYSTEMROOT", r"C:\Windows")
    return env


def _posix_limits() -> None:  # pragma: no cover - POSIX only
    import resource

    resource.setrlimit(resource.RLIMIT_CPU, (60, 60))
    resource.setrlimit(resource.RLIMIT_AS, (512 * 1024 * 1024, 512 * 1024 * 1024))
    resource.setrlimit(resource.RLIMIT_FSIZE, (10 * 1024 * 1024, 10 * 1024 * 1024))


def _kill_tree(proc: subprocess.Popen[str]) -> None:
    if os.name == "nt":
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)], capture_output=True)
    else:  # pragma: no cover - POSIX only
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
    proc.kill()


def run_guarded(
    root: Path, tmp: Path, kind: str, target: str, args: list[str], timeout: float
) -> ExecResult:
    argv = [sys.executable, "-s", str(GUARD), str(root), str(tmp), kind, target, *args]
    kwargs: dict[str, Any] = {}
    if os.name == "nt":
        kwargs["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP
    else:  # pragma: no cover - POSIX only
        kwargs["start_new_session"] = True
        kwargs["preexec_fn"] = _posix_limits
    t0 = time.perf_counter()
    proc = subprocess.Popen(
        argv, cwd=root, env=scrubbed_env(tmp), stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, text=True,
        encoding="utf-8", errors="replace", **kwargs,
    )
    try:
        out, _ = proc.communicate(timeout=timeout)
        timed_out = False
    except subprocess.TimeoutExpired:
        _kill_tree(proc)
        out, _ = proc.communicate()
        timed_out = True
    return ExecResult(proc.returncode, out or "", timed_out,
                      int((time.perf_counter() - t0) * 1000))


def run_tests(sb: Sandbox, args: dict[str, Any], timeout: float) -> str:
    extra = []
    if args.get("target"):
        extra.append(sb.rel(sb.resolve(args["target"])) or ".")
    r = run_guarded(sb.work, sb.tmp, "module", "pytest",
                    ["-q", "-p", "no:cacheprovider", *extra], timeout)
    if r.timed_out:
        raise ToolTimeout(f"run_tests timed out after {timeout:g}s")
    return f"exit code {r.returncode}\n{r.output}"


def run_python(sb: Sandbox, args: dict[str, Any], timeout: float) -> str:
    p = sb.resolve(args["path"])
    if not p.is_file() or p.suffix != ".py":
        raise ToolError("path must be an existing .py file inside /work")
    script_args = args.get("args") or []
    if len(script_args) > MAX_SCRIPT_ARGS or not all(
        isinstance(a, str) and len(a) <= 200 for a in script_args
    ):
        raise ToolError(f"args must be at most {MAX_SCRIPT_ARGS} strings of <=200 chars")
    r = run_guarded(sb.work, sb.tmp, "script", str(p), script_args, timeout)
    if r.timed_out:
        raise ToolTimeout(f"run_python timed out after {timeout:g}s")
    return f"exit code {r.returncode}\n{r.output}"


EXEC_TOOLS = [
    ToolSpec("run_tests", "Run the project's pytest suite (optionally one file/dir).",
             obj({"target": {"type": "string", "description": "Optional test path"}}),
             "execute", run_tests),
    ToolSpec("run_python", "Run a Python script that exists inside /work.",
             obj({"path": {"type": "string"},
                  "args": {"type": "array", "items": {"type": "string"}}}, ["path"]),
             "execute", run_python),
]
