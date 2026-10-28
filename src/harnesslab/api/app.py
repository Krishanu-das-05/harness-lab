"""FastAPI app. `local` mode serves everything; `public` mode is read-only plus the rate-limited
Groq demo and assistant (ADR-0012). Run: `uv run harness serve`.
"""

from __future__ import annotations

import asyncio
import functools
import json
import logging
from collections.abc import AsyncIterator, Callable
from pathlib import Path
from typing import Annotated, Any, Literal

from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi import Path as PathParam
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import Engine

from harnesslab import __version__, evals
from harnesslab.api import assistant
from harnesslab.api.limits import Limiter, client_key
from harnesslab.api.live import LiveRuns, demo_config, demo_tasks
from harnesslab.api.serialize import run_summary, timeline_item
from harnesslab.api.settings import Settings, load_settings
from harnesslab.config import HarnessConfig, Knobs, load_config
from harnesslab.errors import ReplayMismatch
from harnesslab.harness import replay_run
from harnesslab.model import ModelBackend
from harnesslab.runlog import queries
from harnesslab.runlog.db import make_engine
from harnesslab.taskspec import list_tasks, load_task
from harnesslab.tools.registry import ALL_TOOLS

log = logging.getLogger("harnesslab.api")

RunId = Annotated[str, PathParam(pattern=r"^[0-9a-f]{6,32}$")]
EvalId = Annotated[str, PathParam(pattern=r"^[A-Za-z0-9_.-]{1,64}$")]
TaskId = Annotated[str, PathParam(pattern=r"^T\d{2}$")]
Handle = Annotated[str, PathParam(pattern=r"^[0-9a-f]{16}$")]
KNOB_VALUES = {
    "loop": ["react", "plan_execute", "single_pass"],
    "permissions": ["allow_all", "allowlist", "ask_first"],
    "context": ["full", "sliding_window", "compaction"],
    "verification": ["none", "verifier"],
    "recovery": ["none", "retry"],
}
API_CSP = "default-src 'none'; frame-ancestors 'none'"
MAX_FILE_CHARS = 60_000
SSE_POLL_S = 0.25
SSE_MAX_S = 900


class DemoRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    task_id: str = Field(pattern=r"^T\d{2}$")
    knobs: Knobs


class ApprovalRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    approved: bool


class ChatTurn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    role: Literal["user", "assistant"]
    content: str = Field(max_length=2000)


class AskRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    question: str = Field(min_length=2, max_length=1000)
    history: list[ChatTurn] = Field(default_factory=list, max_length=6)


@functools.cache
def _client(provider: str, model: str, timeout_s: float) -> ModelBackend:
    from harnesslab.model.http_chat import HttpChatClient
    from harnesslab.model.providers import get_provider

    return HttpChatClient(get_provider(provider), model, timeout_s=timeout_s)


def _live_backend(config: HarnessConfig) -> ModelBackend:
    """One shared HTTP client per provider/model/timeout (httpx clients are thread-safe)."""
    from harnesslab.registry import build_policies

    return _client(config.provider, config.model,
                   build_policies(config).recovery.timeouts.model_s)


def create_app(
    engine: Engine | None = None,
    settings: Settings | None = None,
    backend_for: Callable[[HarnessConfig], ModelBackend] | None = None,
) -> FastAPI:
    settings = settings or load_settings()
    engine = engine or make_engine()
    backend_for = backend_for or _live_backend
    app = FastAPI(title="Harness Lab API", version=__version__,
                  docs_url="/api/docs" if settings.local else None, redoc_url=None,
                  openapi_url="/api/openapi.json")
    app.add_middleware(CORSMiddleware, allow_origins=list(settings.cors_origins),
                       allow_methods=["GET", "POST"], allow_headers=["Content-Type"],
                       allow_credentials=False)
    live = LiveRuns(engine, backend_for, settings.demo_max_concurrent,
                    settings.approval_timeout_s)
    demo_limit = Limiter(settings.demo_per_client_hourly, settings.demo_daily_cap)
    ask_limit = Limiter(settings.assistant_per_client_hourly, settings.assistant_daily_cap)
    lab_tools = assistant.LabTools(engine, settings.plans_dir)

    @app.middleware("http")
    async def security_headers(request: Request, call_next: Any) -> Any:
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["X-Frame-Options"] = "DENY"
        if not request.url.path.startswith("/api/docs"):
            response.headers["Content-Security-Policy"] = API_CSP
        return response

    @app.exception_handler(Exception)
    async def generic_error(request: Request, exc: Exception) -> JSONResponse:
        log.error("unhandled %s on %s", type(exc).__name__, request.url.path)
        return JSONResponse({"detail": "internal error"}, status_code=500)

    def client(request: Request) -> str:
        address = None
        if settings.client_ip_header:
            address = request.headers.get(settings.client_ip_header)
        return client_key(address or (request.client.host if request.client else None))

    def local_only() -> None:
        if not settings.local:
            raise HTTPException(404, "not found")

    # --- read endpoints --------------------------------------------------------------------

    @app.get("/api/health")
    def health() -> dict[str, Any]:
        return {"ok": True, "version": __version__, "mode": settings.mode}

    def _plans() -> list[evals.EvalPlan]:
        return [evals.load_plan(p) for p in sorted(Path(settings.plans_dir).glob("*.toml"))]

    def _plan(eval_id: str) -> evals.EvalPlan:
        path = Path(settings.plans_dir) / f"{eval_id}.toml"
        if not path.is_file():
            raise HTTPException(404, "unknown eval")
        return evals.load_plan(path)

    @app.get("/api/evals")
    def list_evals() -> list[dict[str, Any]]:
        out = []
        for plan in _plans():
            est = evals.estimate(engine, plan)
            out.append({"eval_id": plan.id, "description": plan.description,
                        "repeats": plan.repeats, "progress": est.__dict__})
        return out

    @app.get("/api/evals/{eval_id}/report")
    def eval_report(eval_id: EvalId, certified_only: bool = True) -> dict[str, Any]:
        return evals.build_report(engine, _plan(eval_id), certified_only=certified_only)

    @app.get("/api/tasks")
    def tasks() -> list[dict[str, Any]]:
        allowed = {t.id for t in demo_tasks()}
        return [{"id": t.id, "slug": t.slug, "title": t.title, "stresses": t.stresses,
                 "expected_effect": t.expected_effect, "prompt": t.prompt.strip(),
                 "toolset": list(t.toolset), "inline": list(t.inline),
                 "fault_profile": t.fault_profile, "approver_rules": t.approver_rules,
                 "files": sorted(p.relative_to(t.workspace_dir).as_posix()
                                 for p in t.workspace_dir.rglob("*") if p.is_file()),
                 "demo": t.id in allowed} for t in list_tasks()]

    @app.get("/api/tasks/{task_id}/files/{path:path}")
    def task_file(task_id: TaskId, path: str) -> dict[str, Any]:
        try:
            task = load_task(task_id)
        except ValueError:
            raise HTTPException(404, "unknown task") from None
        root = task.workspace_dir.resolve()
        target = (root / path).resolve()
        if not target.is_relative_to(root) or not target.is_file():
            raise HTTPException(404, "no such file")
        text = target.read_text(encoding="utf-8", errors="replace")
        return {"path": target.relative_to(root).as_posix(), "content": text[:MAX_FILE_CHARS],
                "truncated": len(text) > MAX_FILE_CHARS}

    @app.get("/api/configs")
    def configs() -> list[dict[str, Any]]:
        out = []
        for p in sorted(Path(settings.configs_dir).glob("*.toml")):
            c = load_config(p)
            out.append({"name": c.name, "config_id": c.config_id, "provider": c.provider,
                        "model": c.model, "knobs": c.knobs.model_dump(),
                        "params": c.identity_params})
        return out

    @app.get("/api/runs")
    def runs(eval_id: Annotated[str | None, Query(pattern=r"^[A-Za-z0-9_.-]{1,64}$")] = None,
             task_id: Annotated[str | None, Query(pattern=r"^T\d{2}$")] = None,
             config_id: Annotated[str | None, Query(pattern=r"^[0-9a-f]{12}$")] = None,
             origin: Annotated[str | None, Query(pattern=r"^[a-z_]{1,16}$")] = None,
             limit: Annotated[int, Query(ge=1, le=200)] = 50,
             offset: Annotated[int, Query(ge=0, le=100_000)] = 0) -> list[dict[str, Any]]:
        rows = queries.search_runs(engine, limit=limit, offset=offset, eval_id=eval_id,
                                   task_id=task_id, config_id=config_id, origin=origin)
        return [run_summary(r, c) for r, c in rows]

    def _run(run_id: str) -> Any:
        run = queries.find_run(engine, run_id)
        if run is None:
            raise HTTPException(404, "unknown run")
        return run

    @app.get("/api/runs/{run_id}")
    def run_detail(run_id: RunId) -> dict[str, Any]:
        run = _run(run_id)
        out = run_summary(run, queries.get_config_row(engine, run.config_id))
        out["header"] = queries.run_header(engine, run.run_id)
        out["checker"] = run.checker_details_json
        out["final_diff"] = queries.artifacts(engine, run.run_id).get("final_diff", "")
        return out

    @app.get("/api/runs/{run_id}/timeline")
    def run_timeline(run_id: RunId) -> list[dict[str, Any]]:
        return [timeline_item(i) for i in queries.timeline(engine, _run(run_id).run_id)]

    @app.get("/api/runs/{run_id}/calls/{seq}")
    def model_call(run_id: RunId, seq: Annotated[int, PathParam(ge=1, le=10_000)]
                   ) -> dict[str, Any]:
        row = queries.model_call(engine, _run(run_id).run_id, seq)
        if row is None:
            raise HTTPException(404, "no model call at that step")
        req = row.request_json
        return {"seq": row.seq, "purpose": row.purpose, "status": row.status,
                "messages": req.get("messages", []),
                "tools": [t["function"]["name"] for t in req.get("tools") or []],
                "response": row.response_json}

    @app.post("/api/runs/{run_id}/replay", dependencies=[Depends(local_only)])
    def replay(run_id: RunId) -> dict[str, Any]:
        try:
            rep = replay_run(engine, _run(run_id).run_id)
        except ReplayMismatch as exc:
            return {"ok": False, "problems": [str(exc)]}
        return {"ok": rep.ok, "problems": rep.problems, "replay_run_id": rep.replay_run_id,
                "passed": rep.passed, "stop_reason": rep.stop_reason}

    # --- live demo -------------------------------------------------------------------------

    def demo_enabled() -> None:
        if not settings.demo_enabled:
            raise HTTPException(404, "the live demo is disabled")

    @app.get("/api/demo/options", dependencies=[Depends(demo_enabled)])
    def demo_options() -> dict[str, Any]:
        return {"model": settings.demo_model, "provider": settings.demo_provider,
                "tasks": [{"id": t.id, "title": t.title, "stresses": t.stresses}
                          for t in demo_tasks()],
                "knobs": KNOB_VALUES, "remaining_today": demo_limit.remaining_today(),
                "approval_timeout_s": settings.approval_timeout_s,
                "excluded_tools": sorted(n for n, s in ALL_TOOLS.items()
                                         if s.category == "execute")}

    @app.post("/api/demo/runs", dependencies=[Depends(demo_enabled)], status_code=201)
    def demo_start(body: DemoRequest, request: Request) -> dict[str, Any]:
        task = next((t for t in demo_tasks() if t.id == body.task_id), None)
        if task is None:
            raise HTTPException(400, "that task is not available in the demo")
        owner = client(request)
        if reason := demo_limit.check(owner):
            raise HTTPException(429, reason)
        config = demo_config(body.knobs, settings.demo_provider, settings.demo_model)
        try:
            run = live.start(task, config, owner)
        except RuntimeError as exc:
            raise HTTPException(429, str(exc)) from None
        return run.status()

    def _live(handle: str, request: Request, owner_only: bool = False) -> Any:
        run = live.get(handle)
        if run is None or (owner_only and run.owner != client(request)):
            raise HTTPException(404, "unknown demo run")
        return run

    @app.get("/api/demo/runs/{handle}", dependencies=[Depends(demo_enabled)])
    def demo_status(handle: Handle, request: Request) -> dict[str, Any]:
        return _live(handle, request).status()

    @app.get("/api/demo/runs/{handle}/events", dependencies=[Depends(demo_enabled)])
    async def demo_events(handle: Handle, request: Request) -> StreamingResponse:
        run = _live(handle, request)

        async def stream() -> AsyncIterator[str]:
            i, waited = 0, 0.0
            while waited < SSE_MAX_S:
                batch = run.since(i)
                for event in batch:
                    yield f"data: {json.dumps(event, default=str)}\n\n"
                i += len(batch)
                if run.done and not run.since(i):
                    return
                if await request.is_disconnected():
                    return
                await asyncio.sleep(SSE_POLL_S)
                waited += SSE_POLL_S

        return StreamingResponse(stream(), media_type="text/event-stream",
                                 headers={"Cache-Control": "no-cache"})

    @app.post("/api/demo/runs/{handle}/approvals/{request_id}",
              dependencies=[Depends(demo_enabled)])
    def demo_approve(handle: Handle,
                     request_id: Annotated[str, PathParam(pattern=r"^[0-9a-f]{12}$")],
                     body: ApprovalRequest, request: Request) -> dict[str, Any]:
        run = _live(handle, request, owner_only=True)
        if not live.decide(run, request_id, body.approved):
            raise HTTPException(409, "that approval is no longer pending")
        return {"ok": True}

    # --- assistant -------------------------------------------------------------------------

    @app.post("/api/assistant")
    def ask(body: AskRequest, request: Request) -> dict[str, Any]:
        if not settings.assistant_enabled:
            raise HTTPException(404, "the assistant is disabled")
        if reason := ask_limit.check(client(request)):
            raise HTTPException(429, reason)
        config = HarnessConfig(name="assistant", provider="groq", model=settings.assistant_model,
                               role="assistant", knobs=Knobs(**{k: v[0] for k, v in
                                                                KNOB_VALUES.items()}))
        return assistant.ask(body.question, [t.model_dump() for t in body.history],
                             backend_for(config), settings.assistant_model, lab_tools)

    return app
