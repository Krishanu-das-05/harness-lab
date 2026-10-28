"""Live demo runs: a background thread per run, an event history for SSE subscribers, and a
human approver for ask_first that waits for the visitor's decision.

Visitors choose a task and knob values only; prompts, tools and the model are fixed by the
server. Tasks with execution tools (run_tests, run_python) are never offered in the demo,
so a public visitor cannot make the server execute model-written code.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import Engine

from harnesslab.config import HarnessConfig, Knobs
from harnesslab.harness import execute_run
from harnesslab.model import ModelBackend
from harnesslab.policies.permissions import Approval
from harnesslab.runlog.schema import new_id
from harnesslab.taskspec import TaskSpec, list_tasks
from harnesslab.tools.base import ToolSpec
from harnesslab.tools.registry import ALL_TOOLS
from harnesslab.types import ToolCall

FINISHED_KEEP_S = 1800
MAX_ARG_PREVIEW = 400


def demo_tasks() -> list[TaskSpec]:
    """Tasks whose toolset has no execution tools."""
    return [t for t in list_tasks()
            if all(ALL_TOOLS[n].category != "execute" for n in t.toolset)]


def demo_config(knobs: Knobs, provider: str, model: str) -> HarnessConfig:
    k = knobs.model_dump()
    name = "demo-" + "-".join(k[x] for x in ("loop", "permissions", "context", "verification",
                                                 "recovery"))
    return HarnessConfig(name=name, provider=provider, model=model, role="demo", knobs=knobs)


@dataclass
class Pending:
    event: threading.Event = field(default_factory=threading.Event)
    approved: bool = False


@dataclass
class LiveRun:
    handle: str
    owner: str
    task_id: str
    config: HarnessConfig
    events: list[dict[str, Any]] = field(default_factory=list)
    run_id: str | None = None
    done: bool = False
    error: str | None = None
    finished_at: float | None = None
    pending: dict[str, Pending] = field(default_factory=dict)
    lock: threading.Lock = field(default_factory=threading.Lock)

    def publish(self, event: dict[str, Any]) -> None:
        with self.lock:
            if self.run_id is None and event.get("run_id"):
                self.run_id = event["run_id"]
            self.events.append({"i": len(self.events), **event})

    def since(self, i: int) -> list[dict[str, Any]]:
        with self.lock:
            return self.events[i:]

    def status(self) -> dict[str, Any]:
        return {"handle": self.handle, "run_id": self.run_id, "task_id": self.task_id,
                "config": self.config.name, "knobs": self.config.knobs.model_dump(),
                "done": self.done, "error": self.error, "events": len(self.events),
                "pending_approvals": [k for k, p in self.pending.items() if not p.event.is_set()]}


class HumanApprover:
    """Asks the visitor through the event stream; no answer within the timeout means deny."""

    def __init__(self, live: LiveRun, timeout_s: float) -> None:
        self.live = live
        self.timeout_s = timeout_s

    def approve(self, call: ToolCall, spec: ToolSpec, ctx: Any) -> Approval:
        request_id = new_id()[:12]
        pending = self.live.pending[request_id] = Pending()
        args = {k: str(v)[:MAX_ARG_PREVIEW] for k, v in call.arguments.items()}
        self.live.publish({"kind": "approval_requested",
                           "payload": {"request_id": request_id, "tool": call.name,
                                       "args": args, "timeout_s": self.timeout_s}})
        answered = pending.event.wait(self.timeout_s)
        if not answered:
            pending.event.set()
            approval = Approval(False, f"no answer within {self.timeout_s:g}s", "timeout")
        else:
            approval = Approval(pending.approved,
                                "approved by visitor" if pending.approved else "denied by visitor",
                                "human")
        self.live.publish({"kind": "approval_resolved",
                           "payload": {"request_id": request_id, "approved": approval.approved,
                                       "decided_by": approval.decided_by}})
        return approval


class LiveRuns:
    def __init__(self, engine: Engine, backend_for: Callable[[HarnessConfig], ModelBackend],
                 max_concurrent: int, approval_timeout_s: float) -> None:
        self.engine = engine
        self.backend_for = backend_for
        self.max_concurrent = max_concurrent
        self.approval_timeout_s = approval_timeout_s
        self.runs: dict[str, LiveRun] = {}
        self.lock = threading.Lock()

    def active(self) -> int:
        return sum(not r.done for r in self.runs.values())

    def _gc(self) -> None:
        now = time.time()
        for handle in [h for h, r in self.runs.items()
                       if r.done and r.finished_at and now - r.finished_at > FINISHED_KEEP_S]:
            del self.runs[handle]

    def start(self, task: TaskSpec, config: HarnessConfig, owner: str) -> LiveRun:
        with self.lock:
            self._gc()
            if self.active() >= self.max_concurrent:
                raise RuntimeError("the demo is busy; try again in a minute")
            live = LiveRun(new_id()[:16], owner, task.id, config)
            self.runs[live.handle] = live
        approver = (HumanApprover(live, self.approval_timeout_s)
                    if config.knobs.permissions == "ask_first" else None)

        def work() -> None:
            try:
                result = execute_run(task, config, engine=self.engine,
                                     backend=self.backend_for(config), mode="record",
                                     origin="demo", observers=[live.publish], approver=approver,
                                     session_id=owner)
                live.publish({"kind": "done", "payload": {
                    "run_id": result.run_id, "passed": result.passed,
                    "stop_reason": result.stop_reason.value}})
            except Exception as exc:  # surfaced to the visitor without internals
                live.error = type(exc).__name__
                live.publish({"kind": "done", "payload": {"error": "the run failed"}})
            finally:
                live.done = True
                live.finished_at = time.time()

        threading.Thread(target=work, name=f"demo-{live.handle}", daemon=True).start()
        return live

    def get(self, handle: str) -> LiveRun | None:
        return self.runs.get(handle)

    def decide(self, live: LiveRun, request_id: str, approved: bool) -> bool:
        pending = live.pending.get(request_id)
        if pending is None or pending.event.is_set():
            return False
        pending.approved = approved
        pending.event.set()
        return True
