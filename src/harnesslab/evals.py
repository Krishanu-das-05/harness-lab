"""Eval plans: which (config, task) cells run how often; status, certification, report.

A plan is a baseline config on a set of tasks plus variants (baseline + one knob changed) on
the tasks that stress their knob. Repeats run round-robin (repeat 0 of every cell first), so
a quota-limited eval stays balanced and resumes where it stopped.
"""

from __future__ import annotations

import statistics
import tomllib
from collections import Counter
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import Engine

from harnesslab import __version__
from harnesslab.config import HarnessConfig, load_config
from harnesslab.errors import ReplayMismatch
from harnesslab.harness import INFRA_ERROR_KINDS, RunResult, git_sha, replay_run, run_series
from harnesslab.measurement import certification_stamp, execution_digest
from harnesslab.model import ModelBackend
from harnesslab.model.pricing import reference_prices
from harnesslab.model.providers import PROVIDERS
from harnesslab.outcomes import failure_type
from harnesslab.runlog import queries
from harnesslab.runlog.schema import RunRow
from harnesslab.stats import compare, holm_adjust, wilson
from harnesslab.taskspec import load_task

FREE_REQUESTS_PER_DAY = 50
DEFAULT_CALLS_PER_RUN = 6.0


class Variant(BaseModel):
    model_config = ConfigDict(extra="forbid")
    config: str
    tasks: list[str]


class EvalPlan(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str
    description: str = ""
    repeats: int = Field(3, ge=1, le=20)
    baseline: str
    baseline_tasks: list[str]
    variants: list[Variant] = []


@dataclass
class Cell:
    config: HarnessConfig
    task_id: str
    role: str  # baseline | variant
    knob: str | None = None  # the knob a variant changes
    value: str | None = None

    @property
    def key(self) -> str:
        return f"{self.config.name}/{self.task_id}"


def load_plan(path: str | Path) -> EvalPlan:
    with open(path, "rb") as fh:
        return EvalPlan.model_validate(tomllib.load(fh))


def plan_cells(plan: EvalPlan) -> list[Cell]:
    """Validate the plan (one knob per variant, same model) and expand it into cells."""
    base = load_config(plan.baseline)
    cells = [Cell(base, load_task(t).id, "baseline") for t in plan.baseline_tasks]
    base_knobs = base.knobs.model_dump()
    for v in plan.variants:
        config = load_config(v.config)
        diff = {k: val for k, val in config.knobs.model_dump().items() if base_knobs[k] != val}
        if len(diff) != 1:
            raise ValueError(f"{v.config}: a variant must change exactly one knob, got {diff}")
        if (config.provider, config.model) != (base.provider, base.model):
            raise ValueError(f"{v.config}: variants must use the baseline model")
        (knob, value), = diff.items()
        cells += [Cell(config, load_task(t).id, "variant", knob, value) for t in v.tasks]
    keys = [c.key for c in cells]
    if len(keys) != len(set(keys)):
        raise ValueError("duplicate cells in plan")
    return sorted(cells, key=lambda cell: cell.task_id)


def _counted(run: RunRow, certified_only: bool) -> bool:
    """Runs that count toward results: completed, not superseded, not an infra failure."""
    return (run.status == "completed" and not run.superseded
            and run.error_kind not in INFRA_ERROR_KINDS
            and (run.certified_version == certification_stamp() or not certified_only))


def cell_runs(engine: Engine, eval_id: str, cell: Cell, certified_only: bool = False
              ) -> list[RunRow]:
    rows = queries.cell_runs(engine, eval_id, cell.config.config_id, cell.task_id)
    spec_hash = load_task(cell.task_id).spec_hash
    return [
        r for r in rows if _counted(r, certified_only) and r.task_spec_hash == spec_hash
        and (queries.run_header(engine, r.run_id) or {}).get("execution_digest") ==
        execution_digest()
    ]


@dataclass
class PlanEstimate:
    cells: int
    runs_total: int
    runs_done: int
    requests_per_run: float
    requests_remaining: int
    days_remaining: float
    requests_per_day: int = FREE_REQUESTS_PER_DAY


def estimate(engine: Engine, plan: EvalPlan) -> PlanEstimate:
    cells = plan_cells(plan)
    done = [r for c in cells for r in cell_runs(engine, plan.id, c)]
    per_run = (statistics.mean(r.model_calls for r in done) if done else DEFAULT_CALLS_PER_RUN)
    total = len(cells) * plan.repeats
    remaining = max(0, total - len(done))
    requests = round(remaining * per_run)
    provider = cells[0].config.provider if cells else "openrouter"
    daily = PROVIDERS[provider].daily_requests or FREE_REQUESTS_PER_DAY
    return PlanEstimate(len(cells), total, len(done), round(per_run, 1), requests,
                        round(requests / daily, 1), daily)


def run_eval(
    engine: Engine,
    plan: EvalPlan,
    backend_for: Callable[[HarnessConfig], ModelBackend],
    *,
    mode: str = "record",
    before_run: Callable[[HarnessConfig], bool] | None = None,
    on_result: Callable[[Cell, int, RunResult | None, str], None] | None = None,
) -> int:
    """Run every missing repeat, round-robin. Stops on a quota guard or infra error.

    Returns the number of new runs.
    """
    cells = plan_cells(plan)
    queries.upsert_eval(engine, plan.id, provider=cells[0].config.provider,
                        model_id=cells[0].config.model,
                        prompt_version=cells[0].config.prompt_version,
                        plan_json=plan.model_dump(), git_sha=git_sha())
    new = 0
    for repeat in range(plan.repeats):
        for cell in cells:
            stopped: list[bool] = []

            def guard(config: HarnessConfig = cell.config, stopped: list[bool] = stopped) -> bool:
                ok = before_run is None or before_run(config)
                if not ok:
                    stopped.append(True)
                return ok

            def report(i: int, result: RunResult | None, note: str, cell: Cell = cell,
                       repeat: int = repeat) -> None:
                if on_result and (result is not None or i == repeat):
                    on_result(cell, i, result, note)

            results = run_series(load_task(cell.task_id), cell.config, engine=engine,
                                 backend=backend_for(cell.config), eval_id=plan.id,
                                 repeats=repeat + 1, mode=mode, before_run=guard,
                                 on_result=report)
            new += len(results)
            if stopped or any(r.error_kind in INFRA_ERROR_KINDS for r in results):
                return new
    return new


@dataclass
class CertifyResult:
    run_id: str
    ok: bool
    problems: list[str] = field(default_factory=list)


def certify(engine: Engine, plan: EvalPlan) -> list[CertifyResult]:
    """Replay every counted run with the current code; stamp the identical ones."""
    stamp = certification_stamp()
    out = []
    for cell in plan_cells(plan):
        for run in cell_runs(engine, plan.id, cell):
            try:
                rep = replay_run(engine, run.run_id)
                res = CertifyResult(run.run_id, rep.ok, rep.problems)
            except ReplayMismatch as exc:
                res = CertifyResult(run.run_id, False, [str(exc)])
            queries.set_certified(engine, run.run_id, stamp if res.ok else None)
            out.append(res)
    return out


def _mean(values: list[float]) -> float:
    return round(statistics.mean(values), 2) if values else 0.0


def cell_summary(cell: Cell, runs: list[RunRow]) -> dict[str, Any]:
    k, n = sum(bool(r.checker_passed) for r in runs), len(runs)
    lo, hi = wilson(k, n)
    return {
        "config": cell.config.name, "config_id": cell.config.config_id, "task_id": cell.task_id,
        "role": cell.role, "knob": cell.knob, "value": cell.value,
        "n": n, "passes": k, "pass_rate": round(k / n, 3) if n else None,
        "ci95": [round(lo, 3), round(hi, 3)],
        "mean_steps": _mean([r.steps for r in runs]),
        "mean_model_calls": _mean([r.model_calls for r in runs]),
        "mean_tokens": _mean([r.prompt_tokens + r.completion_tokens for r in runs]),
        "mean_notional_cost_usd": round(statistics.mean(
            [r.notional_cost_usd for r in runs]), 6) if runs else 0.0,
        "mean_actual_cost_usd": _mean([r.actual_cost_usd for r in runs]),
        "token_range": [min((r.prompt_tokens + r.completion_tokens for r in runs), default=0),
                        max((r.prompt_tokens + r.completion_tokens for r in runs), default=0)],
        "mean_model_s": _mean([r.model_ms / 1000 for r in runs]),
        "stop_reasons": dict(Counter(r.stop_reason or "?" for r in runs)),
        "failure_types": dict(Counter(failure_type(r) for r in runs)),
        "retries": sum(r.retries for r in runs),
        "permission_denials": sum(r.permission_denials for r in runs),
        "approvals_requested": sum(r.approvals_requested for r in runs),
        "run_ids": [r.run_id for r in runs],
    }


def build_report(engine: Engine, plan: EvalPlan, certified_only: bool = True) -> dict[str, Any]:
    cells = plan_cells(plan)
    summaries = {c.key: cell_summary(c, cell_runs(engine, plan.id, c, certified_only))
                 for c in cells}
    base = next(c for c in cells if c.role == "baseline").config
    certified_runs = sum(len(cell_runs(engine, plan.id, c, True)) for c in cells)
    total = len(cells) * plan.repeats
    complete = certified_only and certified_runs == total and all(
        summary["n"] == plan.repeats for summary in summaries.values()
    )
    comparisons = []
    for c in cells:
        if c.role != "variant" or not complete:
            continue
        v, b = summaries[c.key], summaries.get(f"{base.name}/{c.task_id}")
        if b is None or not v["n"] or not b["n"]:
            continue
        cmp = compare(v["passes"], v["n"], b["passes"], b["n"])
        comparisons.append({
            "task_id": c.task_id, "knob": c.knob, "value": c.value, "config": c.config.name,
            "variant": {"passes": v["passes"], "n": v["n"]},
            "baseline": {"passes": b["passes"], "n": b["n"]},
            "diff": round(cmp.diff, 3), "ci95": [round(x, 3) for x in cmp.ci],
            "p_value": round(cmp.p_value, 4), "verdict": cmp.verdict,
            "delta_mean_tokens": round(v["mean_tokens"] - b["mean_tokens"], 1),
            "delta_mean_steps": round(v["mean_steps"] - b["mean_steps"], 2),
            "delta_mean_notional_cost_usd": round(
                v["mean_notional_cost_usd"] - b["mean_notional_cost_usd"], 6),
        })
    for comparison, adjusted in zip(
        comparisons, holm_adjust([c["p_value"] for c in comparisons]), strict=True
    ):
        comparison["adjusted_p_value"] = round(adjusted, 4)
        if adjusted > 0.05:
            comparison["verdict"] = "inconclusive"
    est = estimate(engine, plan)
    all_runs = [r for c in cells for r in cell_runs(engine, plan.id, c, certified_only)]
    prices = reference_prices()
    return {
        "eval_id": plan.id, "description": plan.description, "repeats": plan.repeats,
        "generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "harness_version": __version__, "git_sha": git_sha(),
        "provider": base.provider, "model": base.model, "certified_only": certified_only,
        "progress": asdict(est), "cells": list(summaries.values()), "comparisons": comparisons,
        "complete": complete, "certified_runs": certified_runs,
        "execution_digest": execution_digest(), "certification_stamp": certification_stamp(),
        "failure_types": dict(Counter(failure_type(r) for r in all_runs)),
        "notional_pricing": {"input_per_mtok_usd": prices[0], "output_per_mtok_usd": prices[1],
                             "label": "assumed reference prices, not a provider quote"},
        "conclusion": (
            "Full evaluation certified. No clear task-success difference at the "
            "prespecified Holm-adjusted Fisher threshold."
            if complete and not any(c["verdict"] != "inconclusive" for c in comparisons)
            else "Full evaluation certified; inspect the task-level comparisons."
            if complete else "Evaluation incomplete. No comparative conclusions are available."
        ),
        "statistical_notes": [
            "Pass rates: Wilson 95% intervals; differences: unadjusted Newcombe 95% intervals.",
            "Success verdicts additionally require Holm-adjusted two-sided Fisher p <= 0.05.",
            "At three runs per cell even 3/3 versus 0/3 has unadjusted Fisher p = 0.10.",
            "Tokens, reference cost and failure counts are descriptive, not significance claims.",
            "Seeds differ across configurations; these are independent, not paired, comparisons.",
        ],
    }


def render_markdown(report: dict[str, Any]) -> str:
    p = report["progress"]
    lines = [
        f"# Eval {report['eval_id']}: {report['description']}", "",
        f"Model `{report['model']}` ({report['provider']}), N={report['repeats']} per cell, "
        f"{'certified runs only' if report['certified_only'] else 'all completed runs'}. "
        f"Progress: {p['runs_done']}/{p['runs_total']} runs.", "",
        f"Certified on this execution code: {report['certified_runs']}/{p['runs_total']}. "
        f"**{report['conclusion']}**", "",
        "## Cells", "", "| Config | Task | Pass | 95% CI | Steps | Tokens | Stops |",
        "|---|---|---|---|---|---|---|",
    ]
    for c in report["cells"]:
        rate = f"{c['passes']}/{c['n']}" if c["n"] else "-"
        stops = ", ".join(f"{k} {v}" for k, v in sorted(c["stop_reasons"].items()))
        lines.append(f"| {c['config']} | {c['task_id']} | {rate} | "
                     f"{c['ci95'][0]:.2f}-{c['ci95'][1]:.2f} | {c['mean_steps']} | "
                     f"{c['mean_tokens']:.0f} | {stops or '-'} |")
    lines += ["", "## Variant vs baseline (same task)", "",
              "| Knob | Value | Task | Variant | Baseline | Diff | 95% CI | p | Verdict |",
              "|---|---|---|---|---|---|---|---|---|"]
    for x in report["comparisons"]:
        lines.append(
            f"| {x['knob']} | {x['value']} | {x['task_id']} | "
            f"{x['variant']['passes']}/{x['variant']['n']} | "
            f"{x['baseline']['passes']}/{x['baseline']['n']} | {x['diff']:+.2f} | "
            f"{x['ci95'][0]:+.2f} to {x['ci95'][1]:+.2f} | {x['p_value']:.2f} | "
            f"**{x['verdict']}** |")
    lines += ["", "## Interpretation", ""]
    lines += [f"- {note}" for note in report["statistical_notes"]]
    lines += ["", "Reference cost is an assumed token-price normalization; it is not actual "
              "spend. Incomplete and uncertified runs never support conclusions.", ""]
    return "\n".join(lines)
