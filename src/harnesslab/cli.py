"""`harness` command line: doctor, probe, run, replay, show, runs, tasks, eval, scan-secrets."""

from __future__ import annotations

import argparse
import json
import os
import socket
import ssl
import subprocess
import sys
import tempfile
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from dotenv import load_dotenv

from harnesslab.config import load_config
from harnesslab.model.http_chat import HttpChatClient
from harnesslab.model.providers import get_provider
from harnesslab.model.quota import enough_quota, free_requests_remaining, key_info
from harnesslab.model.tls import make_ssl_context
from harnesslab.types import ModelRequest

DEFAULT_CONFIG = "configs/baseline.toml"


def _ok(msg: str) -> None:
    print(f"[OK]   {msg}")


def _warn(msg: str) -> None:
    print(f"[WARN] {msg}")


def _fail(msg: str) -> None:
    print(f"[FAIL] {msg}")


def _issuer(host: str) -> str:
    """Handshake with the OS trust store and report who issued the leaf certificate."""
    ctx = make_ssl_context()
    with socket.create_connection((host, 443), timeout=10) as raw:
        with ctx.wrap_socket(raw, server_hostname=host) as tls:
            der = tls.getpeercert(binary_form=True)
    fd, pem = tempfile.mkstemp(suffix=".pem")
    try:
        with os.fdopen(fd, "w") as fh:
            fh.write(ssl.DER_cert_to_PEM_cert(der))
        decoded = ssl._ssl._test_decode_cert(pem)  # type: ignore[attr-defined]
        issuer = {k: v for part in decoded.get("issuer", ()) for k, v in part}
        return issuer.get("organizationName") or issuer.get("commonName") or "unknown"
    except Exception:
        return "unknown"
    finally:
        Path(pem).unlink(missing_ok=True)


def cmd_doctor(args: argparse.Namespace) -> int:
    failures = 0
    print(f"Python {sys.version.split()[0]}")
    env = Path(".env")
    if env.exists():
        ignored = subprocess.run(["git", "check-ignore", "-q", ".env"]).returncode == 0
        (_ok if ignored else _fail)(f".env present; gitignored={ignored}")
        failures += 0 if ignored else 1
    else:
        _warn(".env not found (copy .env.example to .env and add your key)")
    for name in ("OPENROUTER_API_KEY", "GROQ_API_KEY"):
        val = os.environ.get(name, "")
        if val and not val.startswith("FAKE"):
            _ok(f"{name} is set")
        else:
            _warn(f"{name} is not set")
    ctx = make_ssl_context()
    _ok(f"TLS context: verify_mode=CERT_REQUIRED={ctx.verify_mode == ssl.CERT_REQUIRED}, "
        f"check_hostname={ctx.check_hostname}")
    for host in ("openrouter.ai", "api.groq.com"):
        try:
            socket.getaddrinfo(host, 443)
            _ok(f"{host}: DNS ok, TLS ok, certificate issued by {_issuer(host)}")
        except Exception as exc:
            failures += 1
            _fail(f"{host}: {type(exc).__name__}: {exc}")
    config = load_config(args.config)
    import httpx

    try:
        with httpx.Client(verify=make_ssl_context(), timeout=20) as client:
            models = client.get("https://openrouter.ai/api/v1/models").json()["data"]
        match = next((m for m in models if m["id"] == config.model), None)
        if match is None:
            failures += 1
            _fail(f"pinned model {config.model} not listed on OpenRouter")
        else:
            tools = "tools" in (match.get("supported_parameters") or [])
            exp = match.get("expiration_date")
            (_ok if tools else _fail)(
                f"pinned model {config.model}: tools={tools}, expires={exp or 'never'}"
            )
            failures += 0 if tools else 1
    except Exception as exc:
        failures += 1
        _fail(f"OpenRouter models list: {type(exc).__name__}")
    if os.environ.get("OPENROUTER_API_KEY", "").startswith("sk-"):
        try:
            client = HttpChatClient(get_provider("openrouter"), config.model)
            info = key_info(client)
            remaining = free_requests_remaining(info)
            _ok(f"OpenRouter key valid; free requests remaining today: {remaining}")
        except Exception as exc:
            failures += 1
            _fail(f"OpenRouter /key: {type(exc).__name__}")
    from harnesslab.runlog.db import db_url, make_engine

    make_engine()
    _ok(f"run log: {db_url()}")
    print("doctor: all green" if not failures else f"doctor: {failures} problem(s)")
    return 1 if failures else 0


PROBE_TOOL = {
    "type": "function",
    "function": {
        "name": "read_file",
        "description": "Read a text file.",
        "parameters": {"type": "object", "properties": {"path": {"type": "string"}},
                       "required": ["path"], "additionalProperties": False},
    },
}


def cmd_probe(args: argparse.Namespace) -> int:
    models = [m.strip() for m in args.models.split(",") if m.strip()]
    provider = get_provider(args.provider)
    planned = 2 * len(models)
    print(f"probe: {len(models)} model(s), up to {planned} requests on {provider.name}")
    if not args.yes:
        print("re-run with --yes to spend the quota")
        return 2
    results = []
    for model in models:
        row: dict[str, Any] = {"model": model}
        try:
            client = HttpChatClient(provider, model)
            if provider.name == "openrouter":
                remaining = free_requests_remaining(key_info(client))
                if remaining is not None and remaining < 2:
                    print("quota exhausted; stopping")
                    break
            messages = [
                {"role": "system", "content": "You are a tool-using assistant."},
                {"role": "user", "content": "Use the read_file tool to read notes.txt, then "
                 "reply with the secret word it contains."},
            ]
            t0 = time.perf_counter()
            r1 = client.send(ModelRequest(model, messages, [PROBE_TOOL], max_tokens=1024,
                                          extra=dict(provider.extra_body)))
            row["latency_ms_1"] = int((time.perf_counter() - t0) * 1000)
            row["provider_returned"] = r1.provider_returned
            call = r1.tool_calls[0] if r1.tool_calls else None
            row["native_tool_call"] = bool(call and call.name == "read_file")
            row["args_valid"] = bool(call and not call.parse_error and "path" in call.arguments)
            if call:
                messages += [r1.assistant_message(), {
                    "role": "tool", "tool_call_id": call.id,
                    "content": "The secret word is 'pelican'.",
                }]
                t0 = time.perf_counter()
                r2 = client.send(ModelRequest(model, messages, [PROBE_TOOL], max_tokens=1024,
                                              extra=dict(provider.extra_body)))
                row["latency_ms_2"] = int((time.perf_counter() - t0) * 1000)
                row["final_ok"] = "pelican" in (r2.content or "").lower()
        except Exception as exc:
            row["error"] = f"{type(exc).__name__}: {str(exc)[:200]}"
        results.append(row)
        print(json.dumps(row))
    out = Path("var/probes")
    out.mkdir(parents=True, exist_ok=True)
    path = out / f"probe-{datetime.now(UTC):%Y%m%dT%H%M%SZ}.json"
    path.write_text(json.dumps(results, indent=2), encoding="utf-8")
    print(f"saved {path}")
    return 0


def _engine():
    from harnesslab.runlog.db import make_engine

    return make_engine()


def cmd_run(args: argparse.Namespace) -> int:
    from harnesslab.harness import execute_run, run_series
    from harnesslab.taskspec import load_task

    config = load_config(args.config)
    if args.model:
        config = config.with_model(config.provider, args.model)
    task = load_task(args.task)
    engine = _engine()
    backend_for, quota_guard = _live_backends(args.reserve)
    client = backend_for(config)

    def quota_ok() -> bool:
        return quota_guard(config)

    def report(i: int, result: Any, note: str) -> None:
        if result is None:
            print(f"repeat {i}: {note}")
        else:
            print(f"repeat {i}: run {result.run_id[:10]} passed={result.passed} "
                  f"stop={result.stop_reason} error={result.error_kind or '-'} "
                  f"calls={result.metrics.get('model_calls')} "
                  f"subchecks={result.checker.subchecks}")

    print(f"task={task.id} config={config.name} ({config.config_id}) model={config.model}")
    if args.eval:
        run_series(task, config, engine=engine, backend=client, eval_id=args.eval,
                   repeats=args.repeats, resume=not args.no_resume, before_run=quota_ok,
                   on_result=report)
    else:
        if not quota_ok():
            return 3
        report(0, execute_run(task, config, engine=engine, backend=client, mode="record",
                              origin="live_owner"), "")
    return 0


def cmd_replay(args: argparse.Namespace) -> int:
    from harnesslab.errors import ReplayMismatch
    from harnesslab.harness import replay_run
    from harnesslab.runlog import queries

    engine = _engine()
    ids = []
    for prefix in args.run_ids:
        run = queries.find_run(engine, prefix)
        if run is None:
            print(f"no unique run matches {prefix!r}")
            return 2
        ids.append(run.run_id)
    if args.eval:
        ids += [r.run_id for r in queries.list_runs(engine, args.eval, limit=1000)
                if r.mode == "record" and r.status == "completed" and not r.superseded]
    if not ids:
        print("nothing to replay (give run ids or --eval)")
        return 2
    failed = 0
    for run_id in ids:
        try:
            report = replay_run(engine, run_id)
        except ReplayMismatch as exc:
            failed += 1
            print(f"replay REFUSED {run_id[:12]}: {exc}")
            continue
        failed += 0 if report.ok else 1
        print(f"replay {'OK' if report.ok else 'DIVERGED'} {run_id[:12]} -> "
              f"{(report.replay_run_id or '-')[:12]} passed={report.passed} "
              f"stop={report.stop_reason}")
        for problem in report.problems:
            print(f"  - {problem}")
    print(f"{len(ids) - failed}/{len(ids)} replayed identically")
    return 1 if failed else 0


def _short(value: Any, n: int = 160) -> str:
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
    text = text.replace("\n", " | ")
    return text if len(text) <= n else text[: n - 3] + "..."


def cmd_show(args: argparse.Namespace) -> int:
    from harnesslab.runlog import queries

    engine = _engine()
    run = queries.find_run(engine, args.run_id)
    if run is None:
        print(f"no unique run matches {args.run_id!r}")
        return 2
    print(f"run {run.run_id} task={run.task_id} config={run.config_id} mode={run.mode} "
          f"passed={run.checker_passed} stop={run.stop_reason} error={run.error_kind or '-'} "
          f"calls={run.model_calls} "
          f"tokens={run.prompt_tokens}+{run.completion_tokens}")
    for item in queries.timeline(engine, run.run_id):
        kind = item["kind"]
        if kind == "model_call":
            resp = item.get("response") or {}
            msg = ((resp.get("choices") or [{}])[0]).get("message", {}) if resp else {}
            calls = [tc["function"]["name"] for tc in msg.get("tool_calls") or []]
            print(f"{item['seq']:>4} model  {item['status']:<14} {item['latency_ms']}ms "
                  f"calls={calls} text={_short(msg.get('content') or item.get('error') or '')}")
        elif kind == "tool_call":
            print(f"{item['seq']:>4} tool   {item['name']:<14} {item['decision']}/"
                  f"{item['status']} args={_short(item['args'], 80)} -> "
                  f"{_short(item['result'], 100)}")
        else:
            print(f"{item['seq']:>4} event  {kind:<14} {_short(item.get('payload', {}))}")
    return 0


def cmd_runs(args: argparse.Namespace) -> int:
    from harnesslab.runlog import queries

    for r in queries.list_runs(_engine(), args.eval, args.limit):
        print(f"{r.run_id[:12]} {r.started_at:%Y-%m-%d %H:%M} {r.task_id} {r.config_id} "
              f"{r.mode:<12} eval={r.eval_id or '-'}#{r.repeat_idx} passed={r.checker_passed} "
              f"stop={r.stop_reason} "
              f"{'(superseded)' if r.superseded else ''}")
    return 0


def cmd_tasks(args: argparse.Namespace) -> int:
    from harnesslab.taskspec import list_tasks, load_task
    from harnesslab.taskverify import verify_task

    tasks = [load_task(args.task)] if getattr(args, "task", None) else list_tasks()
    if args.action == "list":
        for t in tasks:
            print(f"{t.id} {t.slug:<24} stresses={t.stresses:<12} tools={','.join(t.toolset)}")
        return 0
    bad = 0
    for t in tasks:
        for case in verify_task(t):
            bad += 0 if case.ok else 1
            mark = "ok  " if case.ok else "FAIL"
            print(f"[{mark}] {t.id} {case.case:<28} expected_pass={case.expected_pass} "
                  f"got={case.result.passed} {case.result.subchecks}")
    print("all checkers verified" if not bad else f"{bad} checker case(s) wrong")
    return 1 if bad else 0


def _live_backends(reserve: int) -> tuple[Any, Any]:
    """Backend factory (one client per provider/model/timeout) and a quota guard."""
    from harnesslab.model.quota import provider_budget
    from harnesslab.registry import build_policies

    base = os.environ.get("HARNESS_QUOTA_PATH", "var/request-budget.sqlite3")
    budgets: dict[str, Any] = {}
    clients: dict[tuple[str, str, float], HttpChatClient] = {}

    def budget_for(provider: str) -> Any:
        if provider not in budgets:
            budgets[provider] = provider_budget(base, get_provider(provider), reserve)
        return budgets[provider]

    def backend_for(config: Any) -> HttpChatClient:
        timeout = build_policies(config).recovery.timeouts.model_s
        key = (config.provider, config.model, timeout)
        if key not in clients:
            clients[key] = HttpChatClient(get_provider(config.provider), config.model,
                                          timeout_s=timeout,
                                          before_send=budget_for(config.provider).acquire)
        return clients[key]

    def quota_ok(config: Any) -> bool:
        # Groq exposes no read-only quota endpoint; its daily 429s stop the run as infra.
        remaining = (free_requests_remaining(key_info(backend_for(config)))
                     if config.provider == "openrouter" else None)
        ok = budget_for(config.provider).remaining() > 0 and enough_quota(remaining, 1, reserve)
        if not ok:
            print("quota guard: local/provider limit reached; resume after 00:00 UTC")
        return ok

    return backend_for, quota_ok


def cmd_eval(args: argparse.Namespace) -> int:
    from harnesslab import evals

    engine = _engine()
    plan = evals.load_plan(args.plan)
    if args.action == "plan":
        cells = evals.plan_cells(plan)
        for c in cells:
            label = "baseline" if c.role == "baseline" else f"{c.knob}={c.value}"
            done = len(evals.cell_runs(engine, plan.id, c))
            print(f"{c.config.name:<20} {c.task_id} {label:<28} {done}/{plan.repeats}")
        e = evals.estimate(engine, plan)
        print(f"{e.cells} cells, {e.runs_done}/{e.runs_total} runs done; ~{e.requests_per_run} "
              f"requests/run -> ~{e.requests_remaining} requests (~{e.days_remaining} days "
              f"at {e.requests_per_day}/day)")
        return 0
    if args.action == "run":
        backend_for, quota_ok = _live_backends(args.reserve)
        configuration_failed = False

        def report(cell: Any, i: int, result: Any, note: str) -> None:
            nonlocal configuration_failed
            if result is None:
                print(f"{cell.key} #{i}: {note}")
            else:
                configuration_failed |= result.error_kind == "provider_configuration"
                print(f"{cell.key} #{i}: run {result.run_id[:10]} passed={result.passed} "
                      f"stop={result.stop_reason} error={result.error_kind or '-'} "
                      f"calls={result.metrics.get('model_calls')}")

        new = evals.run_eval(engine, plan, backend_for, before_run=quota_ok, on_result=report)
        print(f"{new} new run(s)")
        return 4 if configuration_failed else 0
    if args.action == "certify":
        results = evals.certify(engine, plan)
        for r in results:
            if not r.ok:
                print(f"NOT certified {r.run_id[:12]}: {'; '.join(r.problems)[:300]}")
        ok = sum(r.ok for r in results)
        print(f"certified {ok}/{len(results)} run(s)")
        return 0 if ok == len(results) else 1
    report = evals.build_report(engine, plan, certified_only=not args.all_runs)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    (out / f"{plan.id}.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    (out / f"{plan.id}.md").write_text(evals.render_markdown(report), encoding="utf-8")
    print(evals.render_markdown(report))
    print(f"wrote {out / plan.id}.json and .md")
    return 0


def cmd_serve(args: argparse.Namespace) -> int:
    import uvicorn

    from harnesslab.api.app import create_app

    uvicorn.run(create_app(), host=args.host, port=args.port, access_log=False)
    return 0


def cmd_export(args: argparse.Namespace) -> int:
    from harnesslab.api.export import export_static

    n = export_static(_engine(), args.plan, args.out)
    print(f"exported {n} file(s) to {args.out}")
    return 0


def cmd_scan_secrets(args: argparse.Namespace) -> int:
    from harnesslab import secretscan

    findings = secretscan.scan_worktree()
    if args.staged:
        findings += secretscan.scan_staged()
    if args.history:
        findings += secretscan.scan_history()
    for location, name in findings:
        print(f"[FOUND] {name} at {location}")
    scopes = ["worktree"] + (["staged"] if args.staged else []) + (
        ["history"] if args.history else [])
    print(f"scan-secrets ({', '.join(scopes)}): "
          + ("no secrets found" if not findings else f"{len(findings)} finding(s)"))
    return 1 if findings else 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="harness", description="Harness Lab")
    sub = p.add_subparsers(dest="cmd", required=True)
    d = sub.add_parser("doctor", help="check environment, TLS, keys, quota")
    d.add_argument("--config", default=DEFAULT_CONFIG)
    d.set_defaults(fn=cmd_doctor)
    pr = sub.add_parser("probe", help="tiny tool-calling probe per model (spends quota)")
    pr.add_argument("--models", required=True, help="comma-separated model ids")
    pr.add_argument("--provider", default="openrouter")
    pr.add_argument("--yes", action="store_true")
    pr.set_defaults(fn=cmd_probe)
    r = sub.add_parser("run", help="live run(s) of one task with one config (spends quota)")
    r.add_argument("--task", required=True)
    r.add_argument("--config", default=DEFAULT_CONFIG)
    r.add_argument("--model", help="override the config's model id")
    r.add_argument("--eval", help="eval id; enables repeats/resume")
    r.add_argument("--repeats", type=int, default=1)
    r.add_argument("--no-resume", action="store_true")
    r.add_argument("--reserve", type=int, default=5, help="free requests to keep in reserve")
    r.set_defaults(fn=cmd_run)
    rp = sub.add_parser("replay", help="re-execute a recorded run without calling the model")
    rp.add_argument("run_ids", nargs="*", help="run ids or unique prefixes")
    rp.add_argument("--eval", help="replay every completed recorded run of this eval")
    rp.set_defaults(fn=cmd_replay)
    s = sub.add_parser("show", help="print a run timeline")
    s.add_argument("run_id")
    s.set_defaults(fn=cmd_show)
    ls = sub.add_parser("runs", help="list recent runs")
    ls.add_argument("--eval")
    ls.add_argument("--limit", type=int, default=30)
    ls.set_defaults(fn=cmd_runs)
    t = sub.add_parser("tasks", help="list tasks or verify their checkers")
    t.add_argument("action", choices=["list", "verify"])
    t.add_argument("--task")
    t.set_defaults(fn=cmd_tasks)
    ev = sub.add_parser("eval", help="eval plans: plan | run (spends quota) | certify | report")
    ev.add_argument("action", choices=["plan", "run", "certify", "report"])
    ev.add_argument("--plan", default="evals/full-v1.toml")
    ev.add_argument("--reserve", type=int, default=5, help="free requests to keep in reserve")
    ev.add_argument("--all-runs", action="store_true", help="report uncertified runs too")
    ev.add_argument("--out", default="var/reports")
    ev.set_defaults(fn=cmd_eval)
    sv = sub.add_parser("serve", help="run the HTTP API (HARNESS_API_MODE=local|public)")
    sv.add_argument("--host", default="127.0.0.1")
    sv.add_argument("--port", type=int, default=8000)
    sv.set_defaults(fn=cmd_serve)
    ex = sub.add_parser("export", help="static JSON snapshot of the read API for the web UI")
    ex.add_argument("--plan", default="evals/full-v1.toml")
    ex.add_argument("--out", default="web/public/data")
    ex.set_defaults(fn=cmd_export)
    sc = sub.add_parser("scan-secrets", help="scan worktree (+ staged diff, history) for keys")
    sc.add_argument("--staged", action="store_true")
    sc.add_argument("--history", action="store_true")
    sc.set_defaults(fn=cmd_scan_secrets)
    return p


def main(argv: list[str] | None = None) -> int:
    load_dotenv(Path.cwd() / ".env")
    args = build_parser().parse_args(argv)
    return int(args.fn(args) or 0)


if __name__ == "__main__":
    raise SystemExit(main())
