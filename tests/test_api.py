"""HTTP API: read endpoints, validation, modes, live demo (+ human approvals), assistant, export."""

import time

import pytest
from fastapi.testclient import TestClient

from harnesslab.api.app import create_app
from harnesslab.api.export import export_static
from harnesslab.api.settings import Settings
from harnesslab.harness import replay_run, run_series
from harnesslab.model.scripted import StatelessScript, reply, script
from harnesslab.runlog import queries
from harnesslab.taskspec import load_task
from tests.conftest import scripted_config
from tests.oracles import ORACLES


def backend_for_task(config):
    """Demo backend: answers T02/T03 with their oracles based on the task prompt."""

    class ByPrompt:
        def send(self, req):
            text = req.messages[1]["content"]
            steps = ORACLES["T02"] if "TCP port" in text else ORACLES["T03"]
            return StatelessScript(steps).send(req)

    return ByPrompt()


def make_client(engine, backend_for=backend_for_task, **settings):
    s = Settings(**{"client_ip_header": "x-client", **settings})
    return TestClient(create_app(engine, s, backend_for))


@pytest.fixture
def recorded(engine):
    results = run_series(load_task("T02"), scripted_config(), engine=engine,
                         backend=StatelessScript(ORACLES["T02"]), eval_id="api", repeats=2,
                         mode="scripted")
    return [r.run_id for r in results]


def test_read_endpoints(engine, recorded):
    api = make_client(engine)
    assert api.get("/api/health").json()["mode"] == "local"
    runs = api.get("/api/runs", params={"eval_id": "api"}).json()
    assert {r["run_id"] for r in runs} == set(recorded)
    assert runs[0]["config_name"] == "scripted-baseline" and runs[0]["knobs"]["loop"] == "react"
    assert runs[0]["started_at"].endswith("+00:00"), "SQLite timestamps must remain explicit UTC"
    detail = api.get(f"/api/runs/{recorded[0][:10]}").json()
    assert detail["checker"]["passed"] and detail["header"]["task_id"] == "T02"
    timeline = api.get(f"/api/runs/{recorded[0]}/timeline").json()
    model = next(i for i in timeline if i["kind"] == "model_call")
    assert model["tool_calls"][0]["name"] == "read_file" and "response" not in model
    call = api.get(f"/api/runs/{recorded[0]}/calls/{model['seq']}").json()
    assert call["messages"][0]["role"] == "system" and "read_file" in call["tools"]
    assert api.post(f"/api/runs/{recorded[0]}/replay").json()["ok"]
    tasks = api.get("/api/tasks").json()
    assert len(tasks) == 10
    assert {t["id"] for t in tasks if t["demo"]} == {"T02", "T03", "T04", "T05", "T09"}
    assert "config/base.ini" in next(t for t in tasks if t["id"] == "T02")["files"]
    f = api.get("/api/tasks/T02/files/config/base.ini").json()
    assert "port" in f["content"]
    assert len(api.get("/api/configs").json()) >= 9


@pytest.mark.parametrize("url,status", [
    ("/api/runs/not-hex", 422), ("/api/runs/abcdef0123", 404),
    ("/api/runs", 200), ("/api/runs?limit=500", 422), ("/api/runs?task_id=../x", 422),
    ("/api/tasks/T02/files/../../../pyproject.toml", 404),
    ("/api/tasks/T02/files/..%2F..%2F..%2Fpyproject.toml", 404),
    ("/api/tasks/T02/files/C:/Windows/win.ini", 404),
    ("/api/tasks/T99/files/x", 404), ("/api/evals/..%2Fsecret/report", 404),
])
def test_input_validation_and_traversal(engine, url, status):
    assert make_client(engine).get(url).status_code == status


def test_security_headers_and_public_mode(engine, recorded):
    local = make_client(engine)
    r = local.get("/api/health")
    assert r.headers["x-content-type-options"] == "nosniff"
    assert "default-src 'none'" in r.headers["content-security-policy"]
    public = make_client(engine, mode="public")
    assert public.post(f"/api/runs/{recorded[0]}/replay").status_code == 404
    assert public.get("/api/docs").status_code == 404
    assert public.get(f"/api/runs/{recorded[0]}").status_code == 200


def wait_done(api, handle, timeout=60):
    deadline = time.time() + timeout
    while time.time() < deadline:
        status = api.get(f"/api/demo/runs/{handle}").json()
        if status["done"]:
            return status
        time.sleep(0.1)
    raise AssertionError("demo run did not finish")


def test_demo_run_streams_and_is_recorded(engine):
    api = make_client(engine)
    opts = api.get("/api/demo/options").json()
    assert "run_tests" in opts["excluded_tools"] and opts["model"] == "openai/gpt-oss-20b"
    knobs = {"loop": "react", "permissions": "allow_all", "context": "full",
             "verification": "none", "recovery": "none"}
    started = api.post("/api/demo/runs", json={"task_id": "T02", "knobs": knobs},
                       headers={"x-client": "a"})
    assert started.status_code == 201
    status = wait_done(api, started.json()["handle"])
    body = api.get(f"/api/demo/runs/{status['handle']}/events").text
    assert body.count("data: ") == status["events"] and '"kind": "done"' in body
    run = queries.get_run(engine, status["run_id"])
    assert run.origin == "demo" and run.checker_passed
    assert run.session_id and run.session_id != "a", "client addresses are hashed"
    assert api.post("/api/demo/runs", json={"task_id": "T01", "knobs": knobs},
                    headers={"x-client": "a"}).status_code == 400, "exec tasks are excluded"
    bad = {**knobs, "loop": "free_for_all"}
    assert api.post("/api/demo/runs", json={"task_id": "T02", "knobs": bad}).status_code == 422


def test_demo_rate_limits(engine):
    api = make_client(engine, demo_per_client_hourly=2, demo_daily_cap=3, demo_max_concurrent=9)
    knobs = {"loop": "react", "permissions": "allow_all", "context": "full",
             "verification": "none", "recovery": "none"}

    def start(who):
        return api.post("/api/demo/runs", json={"task_id": "T02", "knobs": knobs},
                        headers={"x-client": who}).status_code

    assert [start("a"), start("a"), start("a")] == [201, 201, 429]
    assert [start("b"), start("c")] == [201, 429], "daily cap is global"


def test_demo_ask_first_waits_for_the_visitor_and_replays(engine):
    api = make_client(engine)
    knobs = {"loop": "react", "permissions": "ask_first", "context": "full",
             "verification": "none", "recovery": "none"}
    handle = api.post("/api/demo/runs", json={"task_id": "T03", "knobs": knobs},
                      headers={"x-client": "owner"}).json()["handle"]
    answered = 0
    deadline = time.time() + 60
    while time.time() < deadline:
        status = api.get(f"/api/demo/runs/{handle}").json()
        for request_id in status["pending_approvals"]:
            other = api.post(f"/api/demo/runs/{handle}/approvals/{request_id}",
                             json={"approved": True}, headers={"x-client": "intruder"})
            assert other.status_code == 404, "only the owner may approve"
            ok = api.post(f"/api/demo/runs/{handle}/approvals/{request_id}",
                          json={"approved": True}, headers={"x-client": "owner"})
            assert ok.status_code == 200
            answered += 1
        if status["done"]:
            break
        time.sleep(0.05)
    assert answered == 8
    run = queries.get_run(engine, status["run_id"])
    assert run.checker_passed and run.approvals_requested == 8
    decided = {i["decided_by"] for i in queries.timeline(engine, run.run_id)
               if i["kind"] == "tool_call" and i["decision"].startswith("ask_")}
    assert decided == {"human"}
    assert replay_run(engine, run.run_id).ok, "human decisions replay from the recording"


def test_demo_approval_timeout_denies(engine):
    api = make_client(engine, approval_timeout_s=0)
    knobs = {"loop": "react", "permissions": "ask_first", "context": "full",
             "verification": "none", "recovery": "none"}
    handle = api.post("/api/demo/runs", json={"task_id": "T03", "knobs": knobs}).json()["handle"]
    status = wait_done(api, handle)
    run = queries.get_run(engine, status["run_id"])
    assert run.permission_denials == 8 and not run.checker_passed


def test_assistant_uses_tools_and_cites_real_runs(engine, recorded):
    prefix = recorded[0][:10]

    def backend_for(config):
        assert config.role == "assistant"
        return StatelessScript(script(
            reply(calls=[("search_runs", {"task_id": "T02"}), ("nope", {})]),
            reply(content=f"T02 passed in run {prefix}; see ADR-0011. Run deadbeef00 is fake."),
        ))

    api = make_client(engine, backend_for=backend_for)
    out = api.post("/api/assistant", json={"question": "Did T02 pass?"}).json()
    assert out["tools_used"] == ["search_runs", "nope"]
    assert out["citations"] == [{"run_id": recorded[0], "task_id": "T02"}]
    too_long = api.post("/api/assistant", json={"question": "x" * 1001})
    assert too_long.status_code == 422
    bad_role = api.post("/api/assistant", json={"question": "hi",
                                                "history": [{"role": "system", "content": "x"}]})
    assert bad_role.status_code == 422


def test_static_export_mirrors_the_api(engine, recorded, tmp_path):
    from harnesslab import evals

    (tmp_path / "plans").mkdir()
    plan = tmp_path / "plans" / "api.toml"
    base = tmp_path / "base.toml"
    base.write_text('name = "scripted-baseline"\nprovider = "scripted"\n'
                    'model = "scripted/oracle"\n[knobs]\nloop = "react"\n'
                    'permissions = "allow_all"\ncontext = "full"\nverification = "none"\n'
                    'recovery = "none"\n', encoding="utf-8")
    plan.write_text(f'id = "api"\nrepeats = 2\nbaseline = "{base.as_posix()}"\n'
                    'baseline_tasks = ["T02"]\n', encoding="utf-8")
    evals.certify(engine, evals.load_plan(plan))
    out = tmp_path / "data"
    stale = out / "api/runs/0123456789abcdef0123456789abcdef.json"
    stale.parent.mkdir(parents=True)
    stale.write_text("{}", encoding="utf-8")
    n = export_static(engine, plan, out)
    assert not stale.exists(), "a run that is no longer certified must not stay published"
    assert n > 20
    assert (out / f"api/runs/{recorded[0]}.json").is_file()
    assert (out / f"api/runs/{recorded[0]}/timeline.json").is_file()
    assert (out / "api/tasks/T02/files/config/base.ini.json").is_file()
    assert (out / "api/runs.json").read_text(encoding="utf-8").count('"run_id"') == 2
