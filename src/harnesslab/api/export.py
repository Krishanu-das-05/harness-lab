"""Static snapshot of the read API for hosting without a server.

Every exported file is the JSON body of a real GET request against the app (local mode), so
the static site and the API can never disagree on shapes. URL -> file: `/api/x/y` ->
`<out>/api/x/y.json`. The run list holds the eval's certified runs only.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient
from sqlalchemy import Engine

from harnesslab import evals
from harnesslab.api.app import create_app
from harnesslab.api.settings import Settings
from harnesslab.secretscan import scan_text


def export_static(engine: Engine, plan_path: str | Path, out: str | Path) -> int:
    plan = evals.load_plan(plan_path)
    settings = Settings(mode="local", demo_enabled=False, assistant_enabled=False,
                        plans_dir=str(Path(plan_path).parent))
    client = TestClient(create_app(engine, settings))
    out = Path(out)
    written = 0
    # Per-run files are rebuilt from scratch: a run that is no longer certified must not
    # survive in the published snapshot.
    stale = out / "api" / "runs"
    if stale.is_dir() and not stale.is_symlink():
        shutil.rmtree(stale)

    def save(url: str, body: Any | None = None) -> Any:
        nonlocal written
        if body is None:
            resp = client.get(url)
            resp.raise_for_status()
            body = resp.json()
        text = json.dumps(body, separators=(",", ":"), default=str)
        if scan_text(text):
            raise RuntimeError(f"refusing to export {url}: it matches a secret pattern")
        path = out / (url.split("?")[0].lstrip("/") + ".json")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        written += 1
        return body

    save("/api/health", {"ok": True, "version": client.get("/api/health").json()["version"],
                         "mode": "static"})
    save("/api/evals")
    save(f"/api/evals/{plan.id}/report")
    tasks = save("/api/tasks")
    for task in tasks:
        for rel in task["files"]:
            save(f"/api/tasks/{task['id']}/files/{rel}")
    save("/api/configs")
    run_ids = [r.run_id for c in evals.plan_cells(plan)
               for r in evals.cell_runs(engine, plan.id, c, certified_only=True)]
    summaries = []
    for run_id in run_ids:
        detail = save(f"/api/runs/{run_id}")
        timeline = save(f"/api/runs/{run_id}/timeline")
        summaries.append({k: v for k, v in detail.items()
                          if k not in ("header", "checker", "final_diff")})
        for item in timeline:
            if item["kind"] == "model_call":
                save(f"/api/runs/{run_id}/calls/{item['seq']}")
    save("/api/runs", summaries)
    return written
