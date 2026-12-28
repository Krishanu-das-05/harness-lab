"""Resume the frozen full evaluation; --watch waits across UTC quota resets.

Default: print progress without inference. --run: one quota-limited batch plus offline
certification/report/export. --watch: repeat daily until complete or interrupted.
Credentials remain in the local environment/dotenv, never in arguments or exported JSON.
"""

from __future__ import annotations

import argparse
import json
import os
import sqlite3
import subprocess
import sys
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
VAR = ROOT / "var"
PIN = VAR / "eval-final"
LOCK = VAR / "eval-final.json"
PLAN = "evals/full-v1.toml"
REPORT = VAR / "reports" / "full-v1.json"
RESERVE = 5  # matches `harness eval run --reserve` default
MIN_RETRY_REQUESTS = 8  # one run plus its rate-limit retries


def git(*args: str, cwd: Path = ROOT) -> str:
    return subprocess.run(
        ["git", *args], cwd=cwd, capture_output=True, text=True, check=True
    ).stdout.strip()


def environment() -> dict[str, str]:
    load_dotenv(ROOT / ".env")
    env = dict(os.environ)
    env["HARNESS_DB_URL"] = f"sqlite:///{(VAR / 'full-eval.db').as_posix()}"
    env["HARNESS_QUOTA_PATH"] = str(VAR / "request-budget.sqlite3")
    env["HARNESS_TASKS_DIR"] = str((PIN if PIN.exists() else ROOT) / "tasks")
    env["PYTHONPATH"] = str((PIN if PIN.exists() else ROOT) / "src")
    env["PYTHONUNBUFFERED"] = "1"
    return env


def command(*args: str) -> None:
    cwd = PIN if PIN.exists() else ROOT
    subprocess.run(
        [sys.executable, "-u", "-m", "harnesslab.cli", *args],
        cwd=cwd, env=environment(), check=True,
    )


def freeze() -> None:
    if LOCK.exists():
        state = json.loads(LOCK.read_text(encoding="utf-8"))
        if not PIN.exists() or git("rev-parse", "HEAD", cwd=PIN) != state["git_sha"]:
            raise RuntimeError("pinned worktree is missing or moved; do not mix execution code")
    else:
        if git("status", "--porcelain", "--untracked-files=no"):
            raise RuntimeError("commit the reviewed tracked changes before freezing a live run")
        if PIN.exists():
            raise RuntimeError("unregistered pin directory exists; inspect it before proceeding")
        sha = git("rev-parse", "HEAD")
        subprocess.run(["git", "worktree", "add", "--detach", str(PIN), sha],
                       cwd=ROOT, check=True)
        LOCK.write_text(json.dumps({"git_sha": sha, "plan": PLAN}, indent=2) + "\n",
                        encoding="utf-8")
    if git("status", "--porcelain", "--untracked-files=no", cwd=PIN):
        raise RuntimeError("the pinned worktree has tracked edits; live inference refused")
    print("Execution worktree is pinned; credentials are loaded locally, not copied/exported.",
          flush=True)


def refresh() -> bool:
    command("eval", "certify", "--plan", PLAN)
    command("eval", "report", "--plan", PLAN, "--out", "../reports")
    command("export", "--plan", PLAN, "--out", "../../web/public/data")
    report = json.loads(REPORT.read_text(encoding="utf-8"))
    progress = report["progress"]
    print(f"Recorded {progress['runs_done']}/{progress['runs_total']}; "
          f"certified {report['certified_runs']}/{progress['runs_total']}.", flush=True)
    if not report["complete"]:
        print("INCOMPLETE: no comparative conclusions. Resume: "
              "uv run python scripts/resume_eval.py --run", flush=True)
    return bool(report["complete"])


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--run", action="store_true", help="spend today's guarded free quota")
    modes.add_argument("--watch", action="store_true", help="continue across daily UTC resets")
    args = parser.parse_args()
    VAR.mkdir(exist_ok=True)
    if not args.run and not args.watch:
        command("eval", "plan", "--plan", PLAN)
        return 0
    # A separate SQLite transaction is a process lock, not a run-log schema migration.
    # The OS releases it after a crash; no stale PID file needs deleting.
    with sqlite3.connect(VAR / "eval-runner-lock.sqlite3", timeout=0) as lease:
        try:
            lease.execute("BEGIN EXCLUSIVE")
        except sqlite3.OperationalError:
            print("Another full-evaluation runner holds the lock. No requests sent.")
            return 2
        freeze()
        while True:
            command("eval", "run", "--plan", PLAN)
            complete = refresh()
            if complete or not args.watch:
                return 0
            time.sleep(max(1, (next_attempt() - datetime.now(UTC)).total_seconds()))


def next_attempt(now: datetime | None = None, remaining: int | None = None) -> datetime:
    """Retry transient upstream limits hourly while the local daily ledger has headroom."""
    now = now or datetime.now(UTC)
    if remaining is None:
        from harnesslab.config import load_config
        from harnesslab.model.providers import get_provider
        from harnesslab.model.quota import provider_budget

        provider = get_provider(load_config(ROOT / "configs" / "baseline.toml").provider)
        remaining = provider_budget(VAR / "request-budget.sqlite3", provider, RESERVE).remaining()
    tomorrow = (now + timedelta(days=1)).replace(hour=0, minute=5, second=0, microsecond=0)
    if remaining >= MIN_RETRY_REQUESTS and now + timedelta(hours=1) < tomorrow:
        when, why = now + timedelta(hours=1), f"{remaining} local requests remain today"
    else:
        when, why = tomorrow, "the daily request allowance is used"
    print(f"Next attempt at {when.isoformat()} ({why}). "
          "Keep this process/computer running; Ctrl+C is safe.", flush=True)
    return when


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        print("\nStopped safely. Resume: uv run python scripts/resume_eval.py --run")
        raise SystemExit(130) from None
    except (RuntimeError, subprocess.CalledProcessError) as error:
        print(f"Runner stopped ({type(error).__name__}). No fallback model or code substitution.")
        print("Inspect the preceding error and resume with: "
              "uv run python scripts/resume_eval.py --run")
        raise SystemExit(1) from None
