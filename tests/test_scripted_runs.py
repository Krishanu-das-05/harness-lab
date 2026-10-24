"""End-to-end runs with scripted models, and record -> replay determinism."""

import pytest
from sqlalchemy import update
from sqlalchemy.orm import Session

from harnesslab.errors import ModelCallError, ReplayMismatch
from harnesslab.harness import execute_run, replay_run, run_series
from harnesslab.model.scripted import ScriptedModel, StatelessScript, reply, script
from harnesslab.runlog import queries
from harnesslab.runlog.schema import EventRow, ModelCallRow, ToolCallRow
from harnesslab.state import StopReason
from harnesslab.taskspec import load_task
from tests.conftest import scripted_config
from tests.oracles import BAD_AGENTS, ORACLES


def run(engine, config, task_id, steps, **kw):
    return execute_run(load_task(task_id), config, engine=engine,
                       backend=ScriptedModel(steps), mode="scripted", **kw)


@pytest.mark.parametrize("task_id", sorted(ORACLES))
def test_oracle_passes_and_replays_identically(engine, config, task_id):
    result = run(engine, config, task_id, ORACLES[task_id])
    assert result.passed, result.checker.subchecks
    assert result.stop_reason == StopReason.FINAL_ANSWER
    report = replay_run(engine, result.run_id)
    assert report.ok, report.problems
    assert (report.stop_reason, report.passed) == ("final_answer", True)
    assert queries.event_signature(engine, result.run_id) == queries.event_signature(
        engine, report.replay_run_id)


@pytest.mark.parametrize("task_id", sorted(BAD_AGENTS))
def test_bad_agent_fails(engine, config, task_id):
    result = run(engine, config, task_id, BAD_AGENTS[task_id])
    assert not result.passed, result.checker.subchecks
    assert result.stop_reason == StopReason.FINAL_ANSWER
    assert replay_run(engine, result.run_id).ok


def test_pass_is_decided_by_checker_not_stop_reason(engine):
    fixed_then_cut_off = run(engine, scripted_config(max_steps=1), "T01", ORACLES["T01"])
    assert fixed_then_cut_off.stop_reason == StopReason.MAX_STEPS
    assert fixed_then_cut_off.passed, "the bug is fixed in the sandbox, so the checker passes"
    confident_but_wrong = run(engine, scripted_config(), "T02",
                              script(reply(calls=[("finish", {"answer": "8000"})])))
    assert confident_but_wrong.stop_reason == StopReason.FINAL_ANSWER
    assert not confident_but_wrong.passed


def test_run_log_contents(engine, config):
    result = run(engine, config, "T01", ORACLES["T01"])
    r = queries.get_run(engine, result.run_id)
    assert (r.model_calls, r.tool_calls, r.steps) == (3, 3, 3)
    assert r.status == "completed" and r.checker_passed
    kinds = [i["kind"] for i in queries.timeline(engine, result.run_id)]
    assert kinds[0] == "run_started" and kinds[-1] == "run_finished"
    seqs = [i["seq"] for i in queries.timeline(engine, result.run_id)]
    assert seqs == list(range(1, len(seqs) + 1)), "one shared, gap-free seq per run"
    diff = queries.artifacts(engine, result.run_id)["final_diff"]
    assert "+    for start in range(len(values) - window + 1):" in diff
    with Session(engine) as s:
        body = s.query(ModelCallRow).filter_by(run_id=result.run_id).first().request_json
    assert "Authorization" not in str(body) and set(body) >= {"model", "messages", "tools"}


def test_run_tests_output_is_normalized(engine, config):
    result = run(engine, config, "T01", ORACLES["T01"])
    test_out = next(i for i in queries.timeline(engine, result.run_id)
                    if i["kind"] == "tool_call" and i["name"] == "run_tests")["result"]
    assert test_out.startswith("exit code 0")
    assert "in <t>s" in test_out and "hl-" not in test_out


def test_model_5xx_stops_with_model_error_and_replays(engine, config):
    result = run(engine, config, "T01",
                 [ModelCallError("http_error", "upstream", http_status=503)])
    assert (result.stop_reason, result.error_kind) == (StopReason.MODEL_ERROR, "http_error")
    assert not result.passed
    report = replay_run(engine, result.run_id)
    assert report.ok and report.stop_reason == "model_error"


def test_rate_limit_is_absorbed_outside_the_knobs(engine, config):
    steps = [ModelCallError("rate_limited", "slow down", http_status=429, retry_after=2),
             *ORACLES["T01"]]
    result = run(engine, config, "T01", steps)
    assert result.passed
    r = queries.get_run(engine, result.run_id)
    assert r.infra_retries == 1 and r.model_calls == 4
    assert replay_run(engine, result.run_id).ok


def test_daily_quota_exhaustion_is_model_error_with_kind(engine, config):
    result = run(engine, config, "T02",
                 [ModelCallError("quota_exhausted", "daily", http_status=429)])
    assert (result.stop_reason, result.error_kind) == (StopReason.MODEL_ERROR, "quota_exhausted")


def test_step_limit(engine):
    result = run(engine, scripted_config(max_steps=2), "T02", ORACLES["T02"])
    assert result.stop_reason == StopReason.MAX_STEPS and not result.passed
    assert queries.get_run(engine, result.run_id).steps == 2


def test_malformed_tool_arguments_become_observations(engine, config):
    steps = script(reply(calls=[("read_file", "{not json")]),
                   reply(calls=[("finish", {"answer": "9443"})]))
    result = run(engine, config, "T02", steps)
    assert result.passed
    r = queries.get_run(engine, result.run_id)
    assert r.malformed_tool_calls == 1
    bad = next(i for i in queries.timeline(engine, result.run_id) if i["kind"] == "tool_call")
    assert bad["status"] == "error" and "invalid JSON" in bad["result"]


def test_tool_outside_toolset_and_escape_rejected(engine, config):
    steps = script(reply(calls=[("run_python", {"path": "x.py"}),
                                ("read_file", {"path": "../../etc/passwd"})]),
                   reply(calls=[("finish", {"answer": "9443"})]))
    result = run(engine, config, "T02", steps)
    calls = [i for i in queries.timeline(engine, result.run_id) if i["kind"] == "tool_call"]
    assert "unknown tool" in calls[0]["result"]
    assert "not allowed" in calls[1]["result"]


def test_replay_divergence_raises_clear_error(engine, config):
    result = run(engine, config, "T02", ORACLES["T02"])
    with Session(engine) as s:
        s.execute(update(ModelCallRow).where(ModelCallRow.run_id == result.run_id,
                                             ModelCallRow.seq > 3).values(request_hash="x"))
        s.commit()
    report = replay_run(engine, result.run_id)
    assert not report.ok
    assert "replay divergence at model call #1" in report.problems[0]
    assert "different request" in report.problems[0]


def test_replay_detects_tool_output_drift(engine, config):
    result = run(engine, config, "T02", ORACLES["T02"])
    with Session(engine) as s:
        row = s.query(ToolCallRow).filter_by(run_id=result.run_id).order_by(ToolCallRow.seq)
        row.first().result_hash = "0" * 64  # pretend the recorded tool output was different
        s.commit()
    report = replay_run(engine, result.run_id)
    assert not report.ok and "differs" in report.problems[0] and "tool_call" in report.problems[0]


def test_replay_uses_no_network(engine, config, monkeypatch):
    import socket

    import httpx

    from harnesslab.model.http_chat import HttpChatClient

    recorded = [run(engine, config, t, ORACLES[t]).run_id for t in sorted(ORACLES)]

    def forbidden(*args, **kwargs):
        raise AssertionError("network used during replay")

    for target, name in [(socket.socket, "connect"), (socket.socket, "connect_ex"),
                         (socket, "create_connection"), (socket, "getaddrinfo"),
                         (httpx.Client, "__init__"), (httpx.AsyncClient, "__init__"),
                         (HttpChatClient, "__init__")]:
        monkeypatch.setattr(target, name, forbidden)
    with pytest.raises(AssertionError, match="network used"):
        httpx.get("https://openrouter.ai")  # the tripwire is live
    for run_id in recorded:
        report = replay_run(engine, run_id)
        assert report.ok, report.problems


def _tamper_header(engine, run_id, **changes):
    with Session(engine) as s:
        row = s.query(EventRow).filter_by(run_id=run_id, kind="run_started").one()
        row.payload_json = {**row.payload_json, **changes}
        s.commit()


@pytest.mark.parametrize("changes,message", [
    ({"task_spec_hash": "0" * 64}, "spec_hash differs"),
    ({"prompts_digest": "0" * 16}, "prompts_digest differs"),
    ({"params": {"max_steps": 3, "max_tokens": 2048, "max_run_tokens": 150_000,
                 "max_run_cost_usd": 0.01}}, "config_id differs"),
])
def test_replay_refuses_changed_recording_inputs(engine, config, changes, message):
    result = run(engine, config, "T02", ORACLES["T02"])
    _tamper_header(engine, result.run_id, **changes)
    with pytest.raises(ReplayMismatch, match=message):
        replay_run(engine, result.run_id)


def test_header_has_model_params_prompt_version(engine, config):
    result = run(engine, config, "T02", ORACLES["T02"])
    header = queries.run_header(engine, result.run_id)
    assert header["format"] == "harnesslab.run/1"
    assert header["model"] == "scripted/oracle" and header["provider"] == "scripted"
    assert header["params"] == config.params.model_dump()
    assert header["prompt_version"] == "v1" and len(header["prompts_digest"]) == 16
    assert header["config_id"] == config.config_id and isinstance(header["seed"], int)
    assert queries.timeline(engine, result.run_id)[0]["kind"] == "run_started"


def test_series_resume_is_idempotent(engine, config):
    task = load_task("T02")
    backend = StatelessScript(ORACLES["T02"])
    first = run_series(task, config, engine=engine, backend=backend, eval_id="e1", repeats=2,
                       mode="scripted")
    assert [r.passed for r in first] == [True, True]
    again = run_series(task, config, engine=engine, backend=backend, eval_id="e1", repeats=3,
                       mode="scripted")
    assert len(again) == 1, "only the missing repeat runs"
    assert len(queries.list_runs(engine, "e1")) == 3


def test_cli_show_replay_runs(tmp_path, monkeypatch, capsys, config):
    from harnesslab.cli import main
    from harnesslab.runlog.db import make_engine

    url = f"sqlite:///{(tmp_path / 'cli.db').as_posix()}"
    monkeypatch.setenv("HARNESS_DB_URL", url)
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    result = run(make_engine(url), config, "T02", ORACLES["T02"])
    assert main(["replay", result.run_id[:12]]) == 0
    assert "replay OK" in capsys.readouterr().out
    assert main(["show", result.run_id]) == 0
    out = capsys.readouterr().out
    assert "tool   read_file" in out and "event  checker" in out
    assert main(["runs"]) == 0
    assert main(["tasks", "list"]) == 0


def test_series_reruns_infra_errors_and_stops_on_quota_guard(engine, config):
    task = load_task("T02")
    quota = ModelCallError("quota_exhausted", "daily", http_status=429)
    run_series(task, config, engine=engine, backend=StatelessScript([quota]), eval_id="e2",
               repeats=2, mode="scripted")
    rows = queries.list_runs(engine, "e2")
    assert len(rows) == 1 and rows[0].error_kind == "quota_exhausted", "series stops after infra"
    again = run_series(task, config, engine=engine, backend=StatelessScript(ORACLES["T02"]),
                       eval_id="e2", repeats=2, mode="scripted")
    assert [r.passed for r in again] == [True, True]
    assert sum(r.superseded for r in queries.list_runs(engine, "e2")) == 1
    blocked = run_series(task, config, engine=engine, backend=StatelessScript(ORACLES["T02"]),
                         eval_id="e3", repeats=2, mode="scripted", before_run=lambda: False)
    assert blocked == []
