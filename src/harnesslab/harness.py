"""Orchestrator: sandbox -> loop -> checker -> run log. Plus replay and resumable series."""

from __future__ import annotations

import subprocess
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import Engine

from harnesslab import __version__
from harnesslab.checking import CheckResult, tree_hashes
from harnesslab.clock import Clock, FakeClock, RealClock
from harnesslab.config import HarnessConfig, Knobs, Params
from harnesslab.errors import ReplayError, ReplayMismatch
from harnesslab.faults import FaultyBackend
from harnesslab.measurement import execution_digest
from harnesslab.model import ModelBackend
from harnesslab.model.gateway import ModelGateway
from harnesslab.model.pricing import notional_cost
from harnesslab.model.providers import get_provider
from harnesslab.model.replayer import Replayer
from harnesslab.policies.permissions import Approver, RecordedApprover
from harnesslab.policies.verification import run_agent
from harnesslab.registry import build_policies
from harnesslab.runlog import queries
from harnesslab.runlog.logger import Observer, RunLogger
from harnesslab.runlog.schema import new_id
from harnesslab.runtime import RunContext
from harnesslab.state import StopReason
from harnesslab.taskspec import TaskSpec, load_task
from harnesslab.tools.sandbox import Sandbox
from harnesslab.types import canonical_json, sha256_hex

MAX_DIFF_CHARS = 20000
# Provider-side limits: not the harness's fault, so a resumed series runs these repeats again.
INFRA_ERROR_KINDS = {
    "rate_limited", "quota_exhausted", "local_quota_exhausted", "provider_configuration"
}


@dataclass
class RunResult:
    run_id: str
    passed: bool  # decided by the task checker on sandbox state, nothing else
    stop_reason: StopReason
    error_kind: str | None
    checker: CheckResult
    final_answer: str | None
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


HEADER_FORMAT = "harnesslab.run/1"


def build_header(task: TaskSpec, config: HarnessConfig, seed: int, mode: str) -> dict[str, Any]:
    """Everything needed to rebuild the run for replay. Logged as the `run_started` event."""
    return {
        "format": HEADER_FORMAT,
        "task_id": task.id,
        "task_spec_hash": task.spec_hash,
        "config_id": config.config_id,
        "config_name": config.name,
        "provider": config.provider,
        "model": config.model,
        "prompt_version": config.prompt_version,
        "prompts_digest": config.prompts_digest,
        "knobs": config.knobs.model_dump(),
        "params": config.params.model_dump(),
        "seed": seed,
        "harness_version": __version__,
        "git_sha": git_sha(),
        "mode": mode,
        "execution_digest": execution_digest(),
    }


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
    clock: Clock | None = None,
    observers: Iterable[Observer] = (),
    keep_sandbox: bool = False,
    approver: Approver | None = None,
    session_id: str | None = None,
) -> RunResult:
    """One run. `approver` replaces the config's approver (a human in the live demo, recorded
    decisions on replay); it only matters for ask_first."""
    policies = build_policies(config)
    if approver is not None and policies.approver is not None:
        policies.approver = approver
    provider = get_provider(config.provider)
    config_id = queries.upsert_config(engine, config)
    queries.upsert_task(engine, task)
    if eval_id:
        queries.upsert_eval(engine, eval_id, provider=config.provider, model_id=config.model,
                            prompt_version=config.prompt_version)
    if seed is None:
        seed = derive_seed(eval_id or new_id(), config_id, task.id, repeat_idx)
    clock = clock or (RealClock() if mode == "record" else FakeClock())
    run_id = new_id()
    logger = RunLogger(engine, run_id, observers)
    sandbox = Sandbox.create(task.workspace_dir)
    header = build_header(task, config, seed, mode)
    logger.start(
        eval_id=eval_id, config_id=config_id, task_id=task.id, task_spec_hash=task.spec_hash,
        repeat_idx=repeat_idx, seed=seed, mode=mode, origin=origin, replay_of_run_id=replay_of,
        harness_version=__version__, git_sha=header["git_sha"], session_id=session_id,
    )
    logger.event("run_started", header)
    if task.fault_profile.get("model_errors") and mode != "replay_model":
        backend = FaultyBackend(backend, task.fault_profile)
    try:
        ctx = RunContext(
            config=config, task=task, sandbox=sandbox, logger=logger,
            gateway=ModelGateway(backend, logger, config.provider, clock), policies=policies,
            provider=provider, seed=seed,
        )
        verdict = run_agent(ctx)
        state = ctx.state
        if state.stop_reason is None:
            raise RuntimeError("loop returned without a stop reason")
        check = task.check(sandbox.work, state.final_answer)
        logger.event("checker", check.as_dict())
        logger.artifact("final_diff", ctx.workspace_diff(MAX_DIFF_CHARS))
        logger.artifact("final_tree", canonical_json(tree_hashes(sandbox.work)))
        logger.event("run_finished", {"stop_reason": state.stop_reason.value,
                                      "error_kind": state.error_kind, "passed": check.passed})
        logger.finish(
            status="completed", stop_reason=state.stop_reason.value, error_kind=state.error_kind,
            checker_passed=check.passed, checker_details_json=check.as_dict(),
            final_answer=state.final_answer, verifier_verdict=verdict.kind, steps=state.step,
            prompt_tokens=state.prompt_tokens, completion_tokens=state.completion_tokens,
            actual_cost_usd=state.cost_usd,
            notional_cost_usd=notional_cost(state.prompt_tokens, state.completion_tokens),
        )
        m = logger.metrics
        return RunResult(run_id, check.passed, state.stop_reason, state.error_kind, check,
                         state.final_answer,
                         {"model_calls": m.model_calls, "tool_calls": m.tool_calls,
                          "steps": state.step, "total_tokens": state.total_tokens})
    except ReplayError as exc:
        logger.event("divergence", getattr(exc, "detail", {"error": str(exc)}))
        logger.finish(status="error", error_text=f"replay: {exc}")
        raise
    except Exception as exc:
        logger.finish(status="error", error_text=type(exc).__name__)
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
    stop_reason: str | None = None
    passed: bool | None = None


def config_from_header(header: dict[str, Any]) -> HarnessConfig:
    """Rebuild the exact config from a recording header, refusing if prompts changed."""
    if header.get("format") != HEADER_FORMAT:
        raise ReplayMismatch(f"unsupported recording format: {header.get('format')}")
    config = HarnessConfig(
        name=header["config_name"], provider=header["provider"], model=header["model"],
        prompt_version=header["prompt_version"], knobs=Knobs(**header["knobs"]),
        params=Params(**header["params"]),
    )
    if config.prompts_digest != header["prompts_digest"]:
        raise ReplayMismatch("prompt files changed since recording (prompts_digest differs)")
    if config.config_id != header["config_id"]:
        raise ReplayMismatch("config differs from the recording (config_id differs)")
    return config


def replay_run(engine: Engine, run_id: str) -> ReplayReport:
    """Re-execute a recorded run with recorded model responses: no model, no network.

    Identical means: every recorded model call consumed with a matching request, and the
    same ordered event signature (which includes the stop reason and checker verdict).
    """
    header = queries.run_header(engine, run_id)
    if header is None:
        raise ValueError(f"unknown run or missing header: {run_id}")
    config = config_from_header(header)
    task = load_task(header["task_id"])
    if task.spec_hash != header["task_spec_hash"]:
        raise ReplayMismatch("task fixture or checker changed since recording (spec_hash differs)")
    replayer = Replayer(queries.recorded_model_calls(engine, run_id))
    approvals = queries.recorded_approvals(engine, run_id)
    approver = (RecordedApprover(approvals)
                if any(a.decided_by != "simulated" for a in approvals) else None)
    observed: list[str] = []
    try:
        result = execute_run(
            task, config, engine=engine, backend=replayer, mode="replay_model",
            origin="replay_check", seed=header["seed"], replay_of=run_id, clock=FakeClock(),
            observers=[lambda e: observed.append(e["run_id"])], approver=approver,
        )
    except ReplayError as exc:
        return ReplayReport(run_id, observed[0] if observed else None, False, [str(exc)])
    problems: list[str] = []
    if replayer.remaining:
        problems.append(f"{replayer.remaining} recorded model call(s) were not consumed")
    recorded = queries.event_signature(engine, run_id)
    replayed = queries.event_signature(engine, result.run_id)
    if recorded != replayed:
        i = next((i for i, (a, b) in enumerate(zip(recorded, replayed, strict=False)) if a != b),
                 min(len(recorded), len(replayed)))
        rec = recorded[i] if i < len(recorded) else "<missing>"
        rep = replayed[i] if i < len(replayed) else "<missing>"
        problems.append(f"event #{i} differs: recorded {rec} / replayed {rep}")
    return ReplayReport(run_id, result.run_id, not problems, problems,
                        result.stop_reason.value, result.passed)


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
            done = existing.status == "completed" and existing.error_kind not in INFRA_ERROR_KINDS
            header = queries.run_header(engine, existing.run_id) or {}
            done = (done and existing.task_spec_hash == task.spec_hash
                    and header.get("execution_digest") == execution_digest())
            if done and resume:
                if on_result:
                    on_result(i, None, "skipped (already recorded)")
                continue
        if before_run is not None and not before_run():
            if on_result:
                on_result(i, None, "stopped (quota guard)")
            break
        if existing is not None:
            queries.supersede(engine, existing.run_id)
        result = execute_run(task, config, engine=engine, backend=backend, mode=mode,
                             eval_id=eval_id, repeat_idx=i)
        results.append(result)
        if on_result:
            on_result(i, result, result.stop_reason.value)
        if result.error_kind in INFRA_ERROR_KINDS:
            break
    return results
