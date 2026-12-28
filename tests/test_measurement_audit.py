"""Regression tests for weaknesses found in the pre-publication measurement audit."""

import shutil
from concurrent.futures import ThreadPoolExecutor

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from harnesslab.checking import apply_overlay
from harnesslab.errors import ModelCallError
from harnesslab.faults import validate_profile
from harnesslab.harness import execute_run, replay_run, run_series
from harnesslab.model.parsing import parse_chat_response
from harnesslab.model.quota import DailyRequestBudget
from harnesslab.model.scripted import ScriptedModel, StatelessScript, reply, script
from harnesslab.policies.context import transcript
from harnesslab.runlog import queries
from harnesslab.runlog.schema import ArtifactRow
from harnesslab.state import StopReason
from harnesslab.taskspec import load_task
from tests.conftest import scripted_config
from tests.oracles import ORACLES, TASK_ORACLES
from tests.test_context_verify_recovery import LONG_T02, Assisted
from tests.test_loop_invariants import assert_tool_calls_paired


@pytest.mark.parametrize("task_id,answer", [
    ("T02", "-9443"),
    ("T04", "not-u-90210"),
    ("T05", "-25482.84"),
    ("T05", "25482.849"),
    ("T09", "-0.27.2"),
    ("T10", "-59987.00"),
    ("T10", "159987.00"),
    ("T10", "59987.001"),
])
def test_checkers_reject_wrong_answers_that_contain_the_target(tmp_path, task_id, answer):
    task = load_task(task_id)
    work = tmp_path / "work"
    shutil.copytree(task.workspace_dir, work)
    if task_id == "T10":
        apply_overlay(work, task.solution_dir)
    assert not task.check(work, answer).passed


@pytest.mark.parametrize("answer", ["25482.84", "25,482.84", "25 482.84"])
def test_invoice_checker_accepts_unambiguous_thousands_formats(tmp_path, answer):
    task = load_task("T05")
    work = tmp_path / "work"
    shutil.copytree(task.workspace_dir, work)
    assert task.check(work, answer).passed


def test_summarizer_can_see_facts_after_verbose_boilerplate():
    text = "Terms and conditions. " * 150 + "\nAmount due: EUR 123.45"
    rendered = transcript([[{"role": "tool", "tool_call_id": "invoice", "content": text}]])
    assert "Amount due: EUR 123.45" in rendered


def test_replay_detects_a_changed_final_filesystem_artifact(engine):
    result = execute_run(load_task("T02"), scripted_config(), engine=engine,
                         backend=ScriptedModel(ORACLES["T02"]), mode="scripted")
    with Session(engine) as session:
        artifact = session.scalar(select(ArtifactRow).where(
            ArtifactRow.run_id == result.run_id, ArtifactRow.kind == "final_tree"))
        artifact.content = "{}"
        session.commit()
    replay = replay_run(engine, result.run_id)
    assert not replay.ok and "artifact" in str(replay.problems)
    assert replay.passed, "the checker verdict alone is not sufficient to certify replay"


def test_quota_refusal_does_not_supersede_a_completed_run(engine):
    task, config = load_task("T02"), scripted_config()
    results = run_series(task, config, engine=engine, backend=StatelessScript(ORACLES["T02"]),
                         eval_id="resume-audit", repeats=1, mode="scripted")
    assert not run_series(
        task, config, engine=engine, backend=StatelessScript(ORACLES["T02"]),
        eval_id="resume-audit", repeats=1, mode="scripted", resume=False,
        before_run=lambda: False,
    )
    active = queries.active_cell_run(engine, "resume-audit", config.config_id, "T02", 0)
    assert active.run_id == results[0].run_id and not active.superseded


def test_verifier_usage_can_trip_the_run_budget(engine):
    backend = ScriptedModel(script(
        reply(calls=[("finish", {"answer": "9443"})]),
        reply(content="PASS", cost=0.02),
    ))
    result = execute_run(load_task("T02"), scripted_config({"verification": "verifier"}),
                         engine=engine, backend=backend, mode="scripted")
    assert result.stop_reason == StopReason.MAX_COST_BUDGET
    assert result.passed, "only the checker decides success, independently of stop reason"


def test_verifier_receives_the_full_original_inline_specification(engine):
    task = load_task("T07")
    backend = ScriptedModel([*TASK_ORACLES["T07"], reply(content="PASS")])
    result = execute_run(task, scripted_config({"verification": "verifier"}),
                         engine=engine, backend=backend, mode="scripted")
    original = (task.workspace_dir / "src/text.py").read_text(encoding="utf-8").rstrip()
    assert original in backend.requests[-1].messages[0]["content"]
    assert result.passed and replay_run(engine, result.run_id).ok


def test_quota_exhaustion_in_the_verifier_excludes_the_run_from_evaluation(engine):
    backend = ScriptedModel([
        *script(reply(calls=[("finish", {"answer": "9443"})])),
        ModelCallError("local_quota_exhausted", "test daily limit reached"),
    ])
    result = execute_run(load_task("T02"), scripted_config({"verification": "verifier"}),
                         engine=engine, backend=backend, mode="scripted")
    assert result.passed
    assert (result.stop_reason, result.error_kind) == (
        StopReason.MODEL_ERROR, "local_quota_exhausted"
    )


def test_auxiliary_tool_hallucinations_are_recorded_not_executed(engine):
    backend = ScriptedModel(script(
        reply(calls=[("finish", {"answer": "9443"})]),
        reply(content="PASS", calls=[("read_file", {"path": "README.md"})]),
    ))
    result = execute_run(load_task("T02"), scripted_config({"verification": "verifier"}),
                         engine=engine, backend=backend, mode="scripted")
    assert assert_tool_calls_paired(engine, result.run_id) == ["ok", "not_executed"]
    assert replay_run(engine, result.run_id).ok


def test_compaction_budget_exhaustion_prevents_the_next_agent_request(engine):
    class ExpensiveSummary(Assisted):
        def send(self, request):
            if request.messages[0]["content"].startswith("You compress"):
                return parse_chat_response(reply(content="Summary", prompt_tokens=200_000))
            return super().send(request)

    result = execute_run(
        load_task("T02"), scripted_config({"context": "compaction"}, context_budget_tokens=1000),
        engine=engine, backend=ExpensiveSummary(LONG_T02), mode="scripted",
    )
    assert result.stop_reason == StopReason.MAX_TOKENS_BUDGET
    model_calls = [item for item in queries.timeline(engine, result.run_id)
                   if item["kind"] == "model_call"]
    assert model_calls[-1]["purpose"] == "compact"
    assert_tool_calls_paired(engine, result.run_id)
    assert replay_run(engine, result.run_id).ok


@pytest.mark.parametrize("profile", [
    {"model_errors": [{"call": True}]},
    {"model_errors": [None]},
    {"model_errors": "not a list"},
    {"model_errors": [{"call": 2}, {"call": 2}]},
    {"tool_errors": [{"tool": "misspelled_tool", "call": 1}]},
])
def test_fault_profiles_fail_fast_instead_of_silently_not_injecting(profile):
    with pytest.raises(ValueError):
        validate_profile(profile, ("read_file", "finish"))


def test_daily_cap_is_atomic_persistent_and_resets_only_on_a_new_day(tmp_path):
    path = tmp_path / "quota.sqlite3"
    budget = DailyRequestBudget(path, limit=2, today=lambda: "2026-12-01")

    def attempt(_):
        try:
            budget.acquire()
            return True
        except ModelCallError as error:
            assert error.kind == "local_quota_exhausted"
            return False

    with ThreadPoolExecutor(max_workers=8) as pool:
        assert sum(pool.map(attempt, range(8))) == 2
    assert DailyRequestBudget(path, limit=2, today=lambda: "2026-12-01").remaining() == 0
    assert DailyRequestBudget(path, limit=2, today=lambda: "2026-12-02").remaining() == 2
