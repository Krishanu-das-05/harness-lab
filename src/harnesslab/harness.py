"""Orchestrator: sandbox -> loop -> (verifier) -> checker -> metrics. Plus replay and series."""

from __future__ import annotations

import difflib
import subprocess
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from sqlalchemy import Engine

from harnesslab import __version__
from harnesslab.checking import CheckResult, changed_paths
from harnesslab.clock import Clock, FakeClock, RealClock
from harnesslab.config import HarnessConfig, Knobs, Params
from harnesslab.errors import (
    ContextOverflow,
    ModelCallError,
    ReplayError,
    ReplayMismatch,
    RunDeadline,
)
from harnesslab.model import ModelBackend
from harnesslab.model.gateway import ModelGateway
from harnesslab.model.pricing import notional_cost
from harnesslab.model.providers import get_provider
from harnesslab.model.replayer import Replayer
from harnesslab.registry import build_policies
from harnesslab.runlog import queries
from harnesslab.runlog.logger import Observer, RunLogger
from harnesslab.runlog.schema import new_id
from harnesslab.runtime import RunContext
from harnesslab.taskspec import TaskSpec, load_task
from harnesslab.tools.sandbox import Sandbox
from harnesslab.types import sha256_hex

MAX_DIFF_CHARS = 20000


@dataclass
class RunResult:
    run_id: str
    outcome: str
    loop_status: str
    checker: CheckResult
    final_answer: str | None
    error: str | None = None
    metrics: dict[str, Any] = field(default_factory=dict)


def derive_seed(eval_id: str | None, config_id: str, task_id: str, repeat_idx: int) -> int:
    return int(sha256_hex(f"{eval_id}|{config_id}|{task_id}|{repeat_idx}")[:8], 16) % 2**31


def git_sha() -> str | None:
    try:
        out = subprocess.run(["git", "rev-parse", "--short", "HEAD"], capture_output=True,
                             text=True, timeout=5)
        return out.stdout.strip() or None if out.returncode == 0 else None
    except (OSError, subprocess.SubprocessError):
        return None


def _lines(path: Path) -> list[str]:
    try:
        return path.read_text(encoding="utf-8").replace("\r\n", "\n").splitlines(True)
    except (FileNotFoundError, UnicodeDecodeError):
        return []


def _final_diff(task: TaskSpec, sandbox: Sandbox) -> str:
    chunks: list[str] = []
    for rel in sorted(changed_paths(task.workspace_dir, sandbox.work)):
        chunks.extend(difflib.unified_diff(
            _lines(task.workspace_dir / rel), _lines(sandbox.work / rel), f"a/{rel}", f"b/{rel}"
        ))
    return "".join(chunks)[:MAX_DIFF_CHARS]


def _outcome(loop_status: str, checker_passed: bool) -> str:
    if loop_status == "infra_error":
        return "infra_error"
    if checker_passed:
        return "pass"
    return "fail" if loop_status == "finished" else loop_status


def execute_run(
    task: TaskSpec,
    config: HarnessConfig,
    *,
    engine: Engine,
    backend: ModelBackend,
    mode: str,
    origin: str = "eval",
    eval_id: str | None = None,
    repeat_idx: int = 0,
    seed: int | None = None,
    replay_of: str | None = None,
    replay_deadline_step: int | None = None,
    clock: Clock | None = None,
    observers: Iterable[Observer] = (),
    keep_sandbox: bool = False,
    logger_hook: Callable[[RunLogger], None] | None = None,
) -> RunResult:
    policies = build_policies(config)
    provider = get_provider(config.provider)
    config_id = queries.upsert_config(engine, config)
    queries.upsert_task(engine, task)
    if eval_id:
        queries.upsert_eval(engine, eval_id, provider=config.provider, model_id=config.model,
                            prompt_version=config.prompt_version)
    if seed is None:
        seed = derive_seed(eval_id or new_id(), config_id, task.id, repeat_idx)
    clock = clock or (FakeClock() if mode != "record" else RealClock())
    run_id = new_id()
    logger = RunLogger(engine, run_id, observers)
    if logger_hook:
        logger_hook(logger)
    sandbox = Sandbox.create(task.workspace_dir)
    logger.start(
        eval_id=eval_id, config_id=config_id, task_id=task.id, task_spec_hash=task.spec_hash,
        repeat_idx=repeat_idx, seed=seed, mode=mode, origin=origin, replay_of_run_id=replay_of,
        harness_version=__version__, git_sha=git_sha(),
    )
    logger.event("run_started", {"task": task.id, "config_id": config_id,
                                 "knobs": config.knobs.model_dump(), "model": config.model,
                                 "provider": config.provider, "mode": mode})
    loop_status, final, error, verdict_kind = "finished", None, None, None
    try:
        ctx = RunContext(
            config=config, task=task, sandbox=sandbox, logger=logger,
            gateway=ModelGateway(backend, logger, config.provider, clock), policies=policies,
            provider=provider, seed=seed, clock=clock,
            replay_deadline_step=replay_deadline_step, replay=mode.startswith("replay"),
        )
        try:
            outcome = policies.loop.run(ctx)
            loop_status, final = outcome.status, outcome.final_answer
            verdict_kind = policies.verifier.verify(ctx, outcome).kind
        except ContextOverflow as exc:
            loop_status = "context_overflow"
            logger.event("overflow", {"est_tokens": exc.est_tokens, "budget": exc.budget})
        except RunDeadline:
            loop_status = "timeout"
        except ModelCallError as exc:
            loop_status = "infra_error" if exc.is_infra else "aborted"
            error = f"model call failed: {exc.kind} {exc.http_status or ''}".strip()
        check = task.check(sandbox.work, final)
        logger.event("checker", check.as_dict())
        logger.artifact("final_diff", _final_diff(task, sandbox))
        outcome_label = _outcome(loop_status, check.passed)
        m = logger.metrics
        logger.event("run_finished", {"outcome": outcome_label, "loop_status": loop_status})
        logger.finish(
            status="completed", outcome=outcome_label, loop_status=loop_status,
            checker_passed=check.passed, checker_details_json=check.as_dict(),
            final_answer=final, error_text=error,
            verifier_verdict=verdict_kind,
            notional_cost_usd=notional_cost(m.prompt_tokens, m.completion_tokens),
        )
        return RunResult(run_id, outcome_label, loop_status, check, final, error,
                         {"model_calls": m.model_calls, "tool_calls": m.tool_calls,
                          "steps": m.steps, "prompt_tokens": m.prompt_tokens,
                          "completion_tokens": m.completion_tokens})
    except ReplayError as exc:
        logger.event("divergence", getattr(exc, "detail", {"error": str(exc)}))
        logger.finish(status="error", outcome="aborted", error_text=f"replay: {exc}")
        raise
    except Exception as exc:
        logger.finish(status="error", outcome="aborted", error_text=type(exc).__name__)
        raise
    finally:
        if not keep_sandbox:
            sandbox.cleanup()


@dataclass
class ReplayReport:
    original_run_id: str
    replay_run_id: str | None
    ok: bool
    problems: list[str]
    divergences: list[dict[str, Any]]
    outcome: str | None = None


def config_from_row(row: Any) -> HarnessConfig:
    return HarnessConfig(
        name=row.name, provider=row.provider, model=row.model_id,
        prompt_version=row.prompt_version, role=row.role,
        knobs=Knobs(**row.knobs_json), params=Params(**row.params_json),
    )


def replay_run(engine: Engine, run_id: str, *, strict: bool = True) -> ReplayReport:
    """Re-execute a recorded run with recorded model responses (zero quota)."""
    run = queries.get_run(engine, run_id)
    if run is None:
        raise ValueError(f"unknown run: {run_id}")
    row = queries.get_config_row(engine, run.config_id)
    assert row is not None
    config = config_from_row(row)
    if config.config_id != run.config_id:
        raise ReplayMismatch("config or prompts changed since recording (config_id differs)")
    task = load_task(run.task_id)
    if task.spec_hash != run.task_spec_hash:
        raise ReplayMismatch("task fixture or checker changed since recording (spec_hash differs)")
    calls = queries.recorded_model_calls(engine, run_id)
    holder: dict[str, RunLogger] = {}

    def on_divergence(detail: dict[str, Any]) -> None:
        if "logger" in holder:
            holder["logger"].event("divergence", detail)

    replayer = Replayer(calls, strict=strict, on_divergence=on_divergence)
    problems: list[str] = []
    try:
        result = execute_run(
            task, config, engine=engine, backend=replayer, mode="replay_model",
            origin="replay_check", seed=run.seed, replay_of=run_id, clock=FakeClock(),
            replay_deadline_step=queries.deadline_step(engine, run_id),
            logger_hook=lambda lg: holder.__setitem__("logger", lg),
        )
    except ReplayError as exc:
        replay_id = holder["logger"].run_id if "logger" in holder else None
        return ReplayReport(run_id, replay_id, False, [str(exc)], replayer.divergences)
    if replayer.remaining:
        problems.append(f"{replayer.remaining} recorded model call(s) were not consumed")
    if result.outcome != run.outcome:
        problems.append(f"outcome differs: recorded {run.outcome}, replayed {result.outcome}")
    if result.checker.passed != run.checker_passed:
        problems.append("checker verdict differs")
    if queries.tool_trace(engine, run_id) != queries.tool_trace(engine, result.run_id):
        problems.append("tool call trace differs (name/decision/status/result hash)")
    if replayer.divergences:
        problems.append(f"{len(replayer.divergences)} request divergence(s)")
    return ReplayReport(run_id, result.run_id, not problems, problems, replayer.divergences,
                        result.outcome)


def run_series(
    task: TaskSpec,
    config: HarnessConfig,
    *,
    engine: Engine,
    backend: ModelBackend,
    eval_id: str,
    repeats: int,
    mode: str = "record",
    resume: bool = True,
    before_run: Callable[[], bool] | None = None,
    on_result: Callable[[int, RunResult | None, str], None] | None = None,
) -> list[RunResult]:
    """Run repeats of one (eval, config, task) cell; resume skips completed repeats."""
    results: list[RunResult] = []
    config_id = queries.upsert_config(engine, config)
    for i in range(repeats):
        existing = queries.active_cell_run(engine, eval_id, config_id, task.id, i)
        if existing is not None:
            done = existing.status == "completed" and existing.outcome != "infra_error"
            if done and resume:
                if on_result:
                    on_result(i, None, "skipped (already recorded)")
                continue
            queries.supersede(engine, existing.run_id)
        if before_run is not None and not before_run():
            if on_result:
                on_result(i, None, "stopped (quota guard)")
            break
        result = execute_run(task, config, engine=engine, backend=backend, mode=mode,
                             eval_id=eval_id, repeat_idx=i)
        results.append(result)
        if on_result:
            on_result(i, result, result.outcome)
        if result.outcome == "infra_error":
            break
    return results
