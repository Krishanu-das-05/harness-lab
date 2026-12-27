"""Read/upsert helpers over the run log. All queries are parameterized via SQLAlchemy."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from sqlalchemy import Engine, select, update
from sqlalchemy.orm import Session

from harnesslab.model.replayer import RecordedCall
from harnesslab.policies.permissions import Approval
from harnesslab.runlog.schema import (
    ArtifactRow,
    ConfigRow,
    EvalRow,
    EventRow,
    ModelCallRow,
    RunRow,
    TaskRow,
    ToolCallRow,
)
from harnesslab.types import canonical_json, sha256_hex

if TYPE_CHECKING:
    from harnesslab.config import HarnessConfig
    from harnesslab.taskspec import TaskSpec


def upsert_config(engine: Engine, config: HarnessConfig) -> str:
    cid = config.config_id
    with Session(engine) as s:
        if s.get(ConfigRow, cid) is None:
            s.add(ConfigRow(
                config_id=cid, name=config.name, knobs_json=config.knobs.model_dump(),
                params_json=config.params.model_dump(), provider=config.provider,
                model_id=config.model, prompt_version=config.prompt_version,
                prompts_digest=config.prompts_digest, role=config.role,
            ))
            s.commit()
    return cid


def upsert_task(engine: Engine, task: TaskSpec) -> None:
    with Session(engine) as s:
        if s.get(TaskRow, (task.id, task.spec_hash)) is None:
            s.add(TaskRow(
                task_id=task.id, spec_hash=task.spec_hash, slug=task.slug, title=task.title,
                stresses=task.stresses, expected_effect=task.expected_effect,
                toolset_json=list(task.toolset),
            ))
            s.commit()


def upsert_eval(engine: Engine, eval_id: str, **fields: Any) -> None:
    with Session(engine) as s:
        if s.get(EvalRow, eval_id) is None:
            s.add(EvalRow(id=eval_id, name=eval_id, **fields))
            s.commit()


def get_run(engine: Engine, run_id: str) -> RunRow | None:
    with Session(engine) as s:
        return s.get(RunRow, run_id)


def find_run(engine: Engine, prefix: str) -> RunRow | None:
    """Resolve a full or unambiguous prefix run id."""
    with Session(engine) as s:
        rows = s.scalars(select(RunRow).where(RunRow.run_id.startswith(prefix)).limit(2)).all()
        return rows[0] if len(rows) == 1 else None


def get_config_row(engine: Engine, config_id: str) -> ConfigRow | None:
    with Session(engine) as s:
        return s.get(ConfigRow, config_id)


def recorded_model_calls(engine: Engine, run_id: str) -> list[RecordedCall]:
    with Session(engine) as s:
        rows = s.scalars(
            select(ModelCallRow).where(ModelCallRow.run_id == run_id).order_by(ModelCallRow.seq)
        ).all()
        return [
            RecordedCall(
                seq=r.seq, attempt=r.attempt, request_hash=r.request_hash,
                request_json=r.request_json, status=r.status, http_status=r.http_status,
                error_message=r.error_message, response_json=r.response_json,
                retry_after_s=r.retry_after_s,
            )
            for r in rows
        ]


def recorded_approvals(engine: Engine, run_id: str) -> list[Approval]:
    """Approver decisions of a run, in order (ask_approved / ask_denied tool calls)."""
    with Session(engine) as s:
        rows = s.scalars(select(ToolCallRow).where(
            ToolCallRow.run_id == run_id, ToolCallRow.decision.in_(("ask_approved", "ask_denied"))
        ).order_by(ToolCallRow.seq)).all()
        return [Approval(r.decision == "ask_approved", r.decision_reason or "", r.decided_by)
                for r in rows]


# `params` is the full dump, which grows when new knobs add (inactive) params; the params that
# matter are covered by `config_id`, which replay verifies and the signature still compares.
HEADER_FIELDS_ALLOWED_TO_DIFFER = {"mode", "git_sha", "harness_version", "params"}


def event_signature(engine: Engine, run_id: str) -> list[tuple[Any, ...]]:
    """The run's ordered event sequence, minus things that legitimately differ on replay
    (timings, run ids, mode/git sha in the header, checker pytest output)."""
    with Session(engine) as s:
        items: list[tuple[int, tuple[Any, ...]]] = []
        for m in s.scalars(select(ModelCallRow).where(ModelCallRow.run_id == run_id)):
            response = sha256_hex(canonical_json(m.response_json)) if m.response_json else None
            items.append((m.seq, ("model_call", m.purpose, m.status, m.request_hash, response)))
        for t in s.scalars(select(ToolCallRow).where(ToolCallRow.run_id == run_id)):
            items.append((t.seq, ("tool_call", t.tool_call_id, t.tool_name, t.decision,
                                  t.status, t.result_hash, canonical_json(t.args_json),
                                  t.decided_by, t.decision_reason)))
        for e in s.scalars(select(EventRow).where(EventRow.run_id == run_id)):
            p = e.payload_json
            if e.kind == "run_started":
                p = {k: v for k, v in p.items() if k not in HEADER_FIELDS_ALLOWED_TO_DIFFER}
            elif e.kind == "checker":
                p = {"passed": p["passed"], "subchecks": p["subchecks"]}
            items.append((e.seq, (e.kind, canonical_json(p))))
        signature = [sig for _, sig in sorted(items, key=lambda i: i[0])]
        artifacts = s.scalars(select(ArtifactRow).where(
            ArtifactRow.run_id == run_id).order_by(ArtifactRow.kind)).all()
        return signature + [("artifact", a.kind, sha256_hex(a.content)) for a in artifacts]


def run_header(engine: Engine, run_id: str) -> dict[str, Any] | None:
    """The recording header: payload of the run's first event (`run_started`)."""
    with Session(engine) as s:
        row = s.scalars(select(EventRow).where(EventRow.run_id == run_id,
                                               EventRow.kind == "run_started")).first()
        return dict(row.payload_json) if row else None


def _row_dict(row: Any) -> dict[str, Any]:
    return {c.key: getattr(row, c.key) for c in row.__table__.columns}


def dump_run(engine: Engine, run_id: str) -> dict[str, Any]:
    """Everything recorded for one run, as plain data (used by the secret scan test)."""
    with Session(engine) as s:
        def rows(model: Any) -> list[dict[str, Any]]:
            q = select(model).where(model.run_id == run_id)
            return [_row_dict(r) for r in s.scalars(q)]

        run = s.get(RunRow, run_id)
        return {
            "run": _row_dict(run) if run else None,
            "model_calls": rows(ModelCallRow),
            "tool_calls": rows(ToolCallRow),
            "events": rows(EventRow),
            "artifacts": rows(ArtifactRow),
        }


def timeline(engine: Engine, run_id: str) -> list[dict[str, Any]]:
    with Session(engine) as s:
        items: list[dict[str, Any]] = []
        for m in s.scalars(select(ModelCallRow).where(ModelCallRow.run_id == run_id)):
            items.append({"seq": m.seq, "kind": "model_call", "purpose": m.purpose,
                          "status": m.status, "latency_ms": m.latency_ms,
                          "prompt_tokens": m.prompt_tokens,
                          "completion_tokens": m.completion_tokens,
                          "est_prompt_tokens": m.est_prompt_tokens,
                          "response": m.response_json, "error": m.error_message})
        for t in s.scalars(select(ToolCallRow).where(ToolCallRow.run_id == run_id)):
            items.append({"seq": t.seq, "kind": "tool_call", "name": t.tool_name,
                          "tool_call_id": t.tool_call_id, "args": t.args_json,
                          "decision": t.decision, "decision_reason": t.decision_reason,
                          "decided_by": t.decided_by, "status": t.status,
                          "result": t.result_text, "duration_ms": t.duration_ms})
        for e in s.scalars(select(EventRow).where(EventRow.run_id == run_id)):
            items.append({"seq": e.seq, "kind": e.kind, "payload": e.payload_json})
        return sorted(items, key=lambda i: i["seq"])


def artifacts(engine: Engine, run_id: str) -> dict[str, str]:
    with Session(engine) as s:
        rows = s.scalars(select(ArtifactRow).where(ArtifactRow.run_id == run_id)).all()
        return {r.kind: r.content for r in rows}


def active_cell_run(
    engine: Engine, eval_id: str, config_id: str, task_id: str, repeat_idx: int
) -> RunRow | None:
    with Session(engine) as s:
        return s.scalars(select(RunRow).where(
            RunRow.eval_id == eval_id, RunRow.config_id == config_id,
            RunRow.task_id == task_id, RunRow.repeat_idx == repeat_idx,
            RunRow.superseded.is_(False),
        )).first()


def cell_runs(engine: Engine, eval_id: str, config_id: str, task_id: str) -> list[RunRow]:
    with Session(engine) as s:
        return list(s.scalars(select(RunRow).where(
            RunRow.eval_id == eval_id, RunRow.config_id == config_id,
            RunRow.task_id == task_id).order_by(RunRow.repeat_idx)).all())


def set_certified(engine: Engine, run_id: str, version: str | None) -> None:
    with Session(engine) as s:
        s.execute(update(RunRow).where(RunRow.run_id == run_id)
                  .values(certified_version=version))
        s.commit()


def supersede(engine: Engine, run_id: str) -> None:
    with Session(engine) as s:
        s.execute(update(RunRow).where(RunRow.run_id == run_id).values(superseded=True))
        s.commit()


def list_runs(engine: Engine, eval_id: str | None = None, limit: int = 50) -> list[RunRow]:
    with Session(engine) as s:
        q = select(RunRow).order_by(RunRow.started_at.desc()).limit(limit)
        if eval_id:
            q = q.where(RunRow.eval_id == eval_id)
        return list(s.scalars(q).all())


def search_runs(engine: Engine, *, limit: int, offset: int = 0, **filters: Any
                ) -> list[tuple[RunRow, ConfigRow | None]]:
    """Runs (newest first) with their config; filters are exact matches on run columns."""
    with Session(engine) as s:
        q = (select(RunRow, ConfigRow).join(ConfigRow, ConfigRow.config_id == RunRow.config_id,
                                            isouter=True)
             .order_by(RunRow.started_at.desc()).limit(limit).offset(offset))
        for key, value in filters.items():
            if value is not None:
                q = q.where(getattr(RunRow, key) == value)
        return [(r, c) for r, c in s.execute(q).all()]


def model_call(engine: Engine, run_id: str, seq: int) -> ModelCallRow | None:
    with Session(engine) as s:
        return s.scalars(select(ModelCallRow).where(ModelCallRow.run_id == run_id,
                                                    ModelCallRow.seq == seq)).first()
