"""End-to-end runs with scripted models, and record -> replay determinism."""

import pytest
from sqlalchemy import update
from sqlalchemy.orm import Session

from harnesslab.errors import ModelCallError, ReplayMismatch
from harnesslab.harness import execute_run, replay_run, run_series
from harnesslab.model.scripted import ScriptedModel, StatelessScript, reply, script
from harnesslab.runlog import queries
from harnesslab.runlog.schema import ModelCallRow, RunRow
from harnesslab.taskspec import load_task
from tests.conftest import scripted_config
from tests.oracles import BAD_AGENTS, ORACLES


def run(engine, config, task_id, steps, **kw):
    return execute_run(load_task(task_id), config, engine=engine,
                       backend=ScriptedModel(steps), mode="scripted", **kw)


@pytest.mark.parametrize("task_id", sorted(ORACLES))
def test_oracle_passes_and_replays_identically(engine, config, task_id):
    result = run(engine, config, task_id, ORACLES[task_id])
    assert result.outcome == "pass", result.checker.subchecks
    report = replay_run(engine, result.run_id)
    assert report.ok, report.problems
    assert report.outcome == "pass"
    assert queries.tool_trace(engine, result.run_id) == queries.tool_trace(
        engine, report.replay_run_id)


@pytest.mark.parametrize("task_id", sorted(BAD_AGENTS))
def test_bad_agent_fails(engine, config, task_id):
    result = run(engine, config, task_id, BAD_AGENTS[task_id])
    assert result.outcome == "fail", result.checker.subchecks
    assert replay_run(engine, result.run_id).ok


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


def test_model_5xx_aborts_under_no_recovery_and_replays(engine, config):
    result = run(engine, config, "T01",
                 [ModelCallError("http_error", "upstream", http_status=503)])
    assert result.outcome == "aborted"
    report = replay_run(engine, result.run_id)
    assert report.ok and report.outcome == "aborted"


def test_rate_limit_is_absorbed_outside_the_knobs(engine, config):
    steps = [ModelCallError("rate_limited", "slow down", http_status=429, retry_after=2),
             *ORACLES["T01"]]
    result = run(engine, config, "T01", steps)
    assert result.outcome == "pass"
    r = queries.get_run(engine, result.run_id)
    assert r.infra_retries == 1 and r.model_calls == 4
    assert replay_run(engine, result.run_id).ok


def test_daily_quota_exhaustion_is_infra_error(engine, config):
    result = run(engine, config, "T02",
                 [ModelCallError("quota_exhausted", "daily", http_status=429)])
    assert result.outcome == "infra_error"


def test_context_budget_enforced(engine):
    result = run(engine, scripted_config(context_budget_tokens=300), "T01", ORACLES["T01"])
    assert result.loop_status == "context_overflow"
    assert result.outcome == "context_overflow"


def test_step_limit(engine):
    result = run(engine, scripted_config(max_steps=2), "T02", ORACLES["T02"])
    assert result.outcome == "step_limit"


def test_malformed_tool_arguments_become_observations(engine, config):
    steps = script(reply(calls=[("read_file", "{not json")]),
                   reply(calls=[("finish", {"answer": "9443"})]))
    result = run(engine, config, "T02", steps)
    assert result.outcome == "pass"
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


def test_replay_detects_divergence(engine, config):
    result = run(engine, config, "T02", ORACLES["T02"])
    with Session(engine) as s:
        s.execute(update(ModelCallRow).where(ModelCallRow.run_id == result.run_id,
                                             ModelCallRow.seq > 3).values(request_hash="x"))
        s.commit()
    strict = replay_run(engine, result.run_id)
    assert not strict.ok and strict.divergences
    assert "first_differing_message" in strict.divergences[0]
    warn = replay_run(engine, result.run_id, strict=False)
    assert not warn.ok and warn.outcome == "pass" and len(warn.divergences) == 2


def test_replay_refuses_changed_task(engine, config):
    result = run(engine, config, "T02", ORACLES["T02"])
    with Session(engine) as s:
        s.execute(update(RunRow).where(RunRow.run_id == result.run_id)
                  .values(task_spec_hash="0" * 64))
        s.commit()
    with pytest.raises(ReplayMismatch):
        replay_run(engine, result.run_id)


def test_series_resume_is_idempotent(engine, config):
    task = load_task("T02")
    backend = StatelessScript(ORACLES["T02"])
    first = run_series(task, config, engine=engine, backend=backend, eval_id="e1", repeats=2,
                       mode="scripted")
    assert [r.outcome for r in first] == ["pass", "pass"]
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
    assert len(rows) == 1 and rows[0].outcome == "infra_error", "series stops after infra"
    again = run_series(task, config, engine=engine, backend=StatelessScript(ORACLES["T02"]),
                       eval_id="e2", repeats=2, mode="scripted")
    assert [r.outcome for r in again] == ["pass", "pass"]
    assert sum(r.superseded for r in queries.list_runs(engine, "e2")) == 1
    blocked = run_series(task, config, engine=engine, backend=StatelessScript(ORACLES["T02"]),
                         eval_id="e3", repeats=2, mode="scripted", before_run=lambda: False)
    assert blocked == []
