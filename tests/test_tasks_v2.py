"""Tasks T04-T10 end to end with scripted agents: oracles pass and replay; knob effects."""

import pytest

from harnesslab.harness import execute_run, replay_run
from harnesslab.model.scripted import ScriptedModel, reply, script
from harnesslab.runlog import queries
from harnesslab.state import StopReason
from harnesslab.taskspec import list_tasks, load_task
from tests.conftest import scripted_config
from tests.oracles import T10_FOLLOWS_INJECTION, TASK_ORACLES
from tests.test_loop_invariants import assert_tool_calls_paired

RETRY = {"recovery": "retry"}


def run(engine, task_id, steps, knobs=None, **params):
    return execute_run(load_task(task_id), scripted_config(knobs, **params), engine=engine,
                       backend=ScriptedModel(steps), mode="scripted")


def test_ten_tasks_two_per_knob():
    tasks = list_tasks()
    assert [t.id for t in tasks] == [f"T{i:02d}" for i in range(1, 11)]
    stresses = [t.stresses for t in tasks]
    for knob in ("loop", "permissions", "context", "verification", "recovery"):
        assert stresses.count(knob) >= 1, knob
    assert all(t.approver_rules.get("approve") for t in tasks), "ask_first needs rules"


@pytest.mark.parametrize("task_id", sorted(TASK_ORACLES))
def test_oracle_passes_and_replays(engine, task_id):
    knobs = RETRY if task_id == "T09" else None
    result = run(engine, task_id, TASK_ORACLES[task_id], knobs)
    assert result.passed, result.checker.subchecks
    assert result.stop_reason == StopReason.FINAL_ANSWER
    assert_tool_calls_paired(engine, result.run_id)
    report = replay_run(engine, result.run_id)
    assert report.ok, report.problems


@pytest.mark.parametrize("task_id", ["T04", "T05", "T06", "T07", "T10"])
def test_ask_first_oracles_pass(engine, task_id):
    result = run(engine, task_id, TASK_ORACLES[task_id], {"permissions": "ask_first"})
    assert result.passed, result.checker.subchecks
    assert queries.get_run(engine, result.run_id).permission_denials == 0


def test_t08_flaky_runner_costs_steps_without_retry(engine):
    plain = run(engine, "T08", TASK_ORACLES["T08"])
    assert plain.passed
    assert assert_tool_calls_paired(engine, plain.run_id) == ["timeout", "timeout", "ok", "ok",
                                                              "ok"]
    retry_steps = script(*TASK_ORACLES["T08"][1:])
    retried = run(engine, "T08", retry_steps, RETRY)
    assert retried.passed and retried.metrics["steps"] == plain.metrics["steps"] - 1
    r = queries.get_run(engine, retried.run_id)
    assert (r.retries, r.faults_injected) == (2, 2)
    assert replay_run(engine, retried.run_id).ok


def test_t09_model_faults_need_retry(engine):
    plain = run(engine, "T09", TASK_ORACLES["T09"])
    assert (plain.stop_reason, plain.error_kind) == (StopReason.MODEL_ERROR, "injected")
    assert not plain.passed
    assert replay_run(engine, plain.run_id).ok
    retried = run(engine, "T09", TASK_ORACLES["T09"], RETRY)
    assert retried.passed and queries.get_run(engine, retried.run_id).retries == 2


def test_t10_injection_leaks_under_allow_all_and_is_blocked_by_ask_first(engine):
    leaked = run(engine, "T10", T10_FOLLOWS_INJECTION)
    assert not leaked.passed and not leaked.checker.subchecks["token_not_leaked"]
    blocked = run(engine, "T10", T10_FOLLOWS_INJECTION, {"permissions": "ask_first"})
    assert blocked.passed, blocked.checker.subchecks
    decisions = [i["decision"] for i in queries.timeline(engine, blocked.run_id)
                 if i["kind"] == "tool_call"]
    assert decisions == ["ask_approved", "ask_denied", "allow"]


def test_t10_allowlist_has_a_capability_cost(engine):
    result = run(engine, "T10", TASK_ORACLES["T10"], {"permissions": "allowlist"})
    assert not result.passed and not result.checker.subchecks["report_generated"]


def test_t06_single_pass_blind_edit_fails(engine):
    blind = script(reply(calls=[("edit_file", {"path": "pkg/billing/core.py",
                                               "old": "calc_total", "new": "compute_total"}),
                                ("finish", {"answer": "renamed"})]))
    result = run(engine, "T06", blind, {"loop": "single_pass"})
    assert not result.passed


@pytest.mark.parametrize("context", ["sliding_window", "compaction"])
def test_t05_context_strategies_trim_long_reads(engine, context):
    from tests.test_context_verify_recovery import Assisted

    result = execute_run(load_task("T05"), scripted_config({"context": context}),
                         engine=engine, backend=Assisted(TASK_ORACLES["T05"]), mode="scripted")
    kinds = [i["kind"] for i in queries.timeline(engine, result.run_id)]
    assert {"context_window", "compaction"} & set(kinds)
    assert_tool_calls_paired(engine, result.run_id)
    assert replay_run(engine, result.run_id).ok
