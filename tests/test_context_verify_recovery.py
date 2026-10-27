"""Context, verification and recovery knobs, plus deterministic fault injection."""

from dataclasses import replace

import pytest

from harnesslab.clock import FakeClock
from harnesslab.errors import ModelCallError
from harnesslab.faults import validate_profile
from harnesslab.harness import execute_run, replay_run
from harnesslab.model.parsing import parse_chat_response
from harnesslab.model.scripted import ScriptedModel, reply, script
from harnesslab.policies.context import units
from harnesslab.policies.verification import parse_verdict
from harnesslab.registry import build_policies
from harnesslab.runlog import queries
from harnesslab.state import StopReason
from harnesslab.taskspec import load_task
from tests.conftest import scripted_config
from tests.oracles import ORACLES
from tests.test_loop_invariants import assert_tool_calls_paired


class Assisted:
    """A scripted agent whose verifier and summarizer calls are answered separately."""

    def __init__(self, steps, verdicts=("PASS",), summary="Found: port 9443 in prod.ini."):
        self.agent = ScriptedModel(steps)
        self.verdicts = list(verdicts)
        self.summary = summary
        self.kinds: list[str] = []

    def send(self, req):
        first = req.messages[0]["content"]
        if first.startswith("You are reviewing"):
            self.kinds.append("verify")
            text = self.verdicts.pop(0) if len(self.verdicts) > 1 else self.verdicts[0]
            return parse_chat_response(reply(content=text))
        if first.startswith("You compress"):
            self.kinds.append("compact")
            return parse_chat_response(reply(content=self.summary))
        self.kinds.append("act")
        return self.agent.send(req)


def run(engine, knobs, task, backend, clock=None, **params):
    task = load_task(task) if isinstance(task, str) else task
    return execute_run(task, scripted_config(knobs, **params), engine=engine, backend=backend,
                       mode="scripted", clock=clock or FakeClock())


def events(engine, run_id, kind):
    return [i["payload"] for i in queries.timeline(engine, run_id) if i["kind"] == kind]


READS = ["README.md", "docs/PRECEDENCE.md", "config/base.ini", "config/env/staging.ini",
         "config/env/prod.ini", "deploy/staging.env", "deploy/prod.env"]
LONG_T02 = script(*[reply(calls=[("read_file", {"path": p})]) for p in READS],
                  reply(calls=[("finish", {"answer": "9443"})]))


# --- context ----------------------------------------------------------------------------------

def test_units_keep_tool_results_with_their_call():
    msgs = [{"role": "system"}, {"role": "user"}, {"role": "assistant", "tool_calls": [1, 2]},
            {"role": "tool"}, {"role": "tool"}, {"role": "user"}, {"role": "assistant"}]
    assert [len(u) for u in units(msgs)] == [3, 1, 1]


def test_full_history_sends_everything(engine):
    model = ScriptedModel(LONG_T02)
    result = run(engine, {}, "T02", model)
    assert result.passed
    assert len(model.requests[-1].messages) == 2 + 2 * len(READS)


def test_sliding_window_trims_pairs_and_replays(engine):
    model = ScriptedModel(LONG_T02)
    result = run(engine, {"context": "sliding_window"}, "T02", model,
                 context_budget_tokens=1000)
    assert result.passed
    trims = events(engine, result.run_id, "context_window")
    assert trims and all(t["dropped_messages"] > 0 for t in trims)
    last = model.requests[-1].messages
    assert len(last) < 2 + 2 * len(READS) and "earlier messages were removed" in last[2]["content"]
    assert last[:2] == model.requests[0].messages[:2], "system + task are always kept"
    assert_tool_calls_paired(engine, result.run_id)
    assert replay_run(engine, result.run_id).ok


def test_compaction_summarizes_counts_a_step_and_replays(engine):
    backend = Assisted(LONG_T02)
    result = run(engine, {"context": "compaction"}, "T02", backend, context_budget_tokens=1000,
                 compact_keep_units=2)
    assert result.passed and "compact" in backend.kinds
    comp = events(engine, result.run_id, "compaction")
    assert comp and comp[0]["est_tokens_after"] < comp[0]["est_tokens_before"]
    r = queries.get_run(engine, result.run_id)
    assert r.steps == r.model_calls == len(backend.kinds)
    purposes = [i["purpose"] for i in queries.timeline(engine, result.run_id)
                if i["kind"] == "model_call"]
    assert purposes.count("compact") == backend.kinds.count("compact")
    assert_tool_calls_paired(engine, result.run_id)
    assert replay_run(engine, result.run_id).ok


def test_compaction_without_steps_left_falls_back_to_window(engine):
    backend = Assisted(LONG_T02)
    result = run(engine, {"context": "compaction"}, "T02", backend, context_budget_tokens=1000,
                 max_steps=len(READS) + 1)
    assert result.stop_reason in (StopReason.FINAL_ANSWER, StopReason.MAX_STEPS)
    assert events(engine, result.run_id, "context_window") or events(
        engine, result.run_id, "compaction")
    assert queries.get_run(engine, result.run_id).steps <= len(READS) + 1


# --- verification -----------------------------------------------------------------------------

@pytest.mark.parametrize("text,kind", [("PASS", "pass"), ("**PASS** looks good", "pass"),
                                       ("FAIL: wrong port", "fail"), ("fail.", "fail"),
                                       ("I think it is fine", "unclear"), ("", "unclear")])
def test_parse_verdict(text, kind):
    assert parse_verdict(text).kind == kind


def test_verifier_pass_is_recorded(engine):
    backend = Assisted(ORACLES["T02"])
    result = run(engine, {"verification": "verifier"}, "T02", backend)
    assert result.passed and backend.kinds[-1] == "verify"
    r = queries.get_run(engine, result.run_id)
    assert r.verifier_verdict == "pass" and r.steps == r.model_calls == 4
    assert replay_run(engine, result.run_id).ok


def test_verifier_fail_feeds_back_and_agent_fixes(engine):
    steps = script(reply(calls=[("finish", {"answer": "8000"})]),
                   reply(calls=[("read_file", {"path": "config/env/prod.ini"})]),
                   reply(calls=[("finish", {"answer": "9443"})]))
    backend = Assisted(steps, verdicts=["FAIL: settings are layered; check prod overrides",
                                        "PASS"])
    result = run(engine, {"verification": "verifier"}, "T02", backend)
    assert result.passed and result.final_answer == "9443"
    assert [e["kind"] for e in events(engine, result.run_id, "verdict")] == ["fail", "pass"]
    assert "layered" in backend.agent.requests[1].messages[-1]["content"]
    assert result.stop_reason == StopReason.FINAL_ANSWER
    assert replay_run(engine, result.run_id).ok


def test_verifier_rounds_are_capped_and_skip_without_answer(engine):
    steps = script(reply(calls=[("finish", {"answer": "8000"})]))
    result = run(engine, {"verification": "verifier"}, "T02", Assisted(steps, ["FAIL: no"]),
                 max_verify_rounds=0)
    assert not result.passed
    assert queries.get_run(engine, result.run_id).verifier_verdict == "fail"
    capped = run(engine, {"verification": "verifier"}, "T02", Assisted(ORACLES["T02"]),
                 max_steps=2)
    assert queries.get_run(engine, capped.run_id).verifier_verdict == "skipped"


def test_no_verifier_logs_nothing_new(engine):
    result = run(engine, {}, "T02", ScriptedModel(ORACLES["T02"]))
    assert events(engine, result.run_id, "verdict") == []
    assert queries.get_run(engine, result.run_id).verifier_verdict == "skipped"


# --- recovery + faults ------------------------------------------------------------------------

def with_faults(task_id, **profile):
    return replace(load_task(task_id), fault_profile=profile)


def test_injected_model_fault_kills_run_without_recovery(engine):
    task = with_faults("T02", model_errors=[{"call": 1}])
    result = run(engine, {}, task, ScriptedModel(ORACLES["T02"]))
    assert (result.stop_reason, result.error_kind) == (StopReason.MODEL_ERROR, "injected")
    assert queries.get_run(engine, result.run_id).faults_injected == 1


def test_retry_recovers_from_injected_model_faults_with_backoff(engine):
    task = with_faults("T02", model_errors=[{"call": 1}, {"call": 2}])
    clock = FakeClock()
    result = run(engine, {"recovery": "retry"}, task, ScriptedModel(ORACLES["T02"]), clock=clock)
    assert result.passed
    r = queries.get_run(engine, result.run_id)
    assert (r.retries, r.faults_injected, r.model_calls) == (2, 2, 5)
    assert clock.sleeps == [2.0, 4.0]
    assert r.steps == 3, "retries are attempts of the same step"


def test_retry_gives_up_after_max_retries(engine):
    task = with_faults("T02", model_errors=[{"call": n} for n in (1, 2, 3)])
    result = run(engine, {"recovery": "retry"}, task, ScriptedModel(ORACLES["T02"]),
                 max_retries=2)
    assert (result.stop_reason, result.error_kind) == (StopReason.MODEL_ERROR, "injected")


def test_retry_skips_client_errors_and_retries_5xx(engine):
    bad_request = ModelCallError("http_error", "bad", http_status=400)
    result = run(engine, {"recovery": "retry"}, "T02", ScriptedModel([bad_request]))
    assert queries.get_run(engine, result.run_id).retries == 0
    flaky = ModelCallError("http_error", "upstream", http_status=503)
    result = run(engine, {"recovery": "retry"}, "T02",
                 ScriptedModel([flaky, *ORACLES["T02"]]))
    assert result.passed and queries.get_run(engine, result.run_id).retries == 1
    assert replay_run(engine, result.run_id).ok


def test_tool_fault_is_a_timeout_observation_or_retried(engine):
    task = with_faults("T01", tool_errors=[{"tool": "run_tests", "call": 1}])
    plain = run(engine, {}, task, ScriptedModel(ORACLES["T01"]))
    statuses = assert_tool_calls_paired(engine, plain.run_id)
    assert statuses == ["ok", "timeout", "ok"]
    retried = run(engine, {"recovery": "retry"}, task, ScriptedModel(ORACLES["T01"]))
    assert assert_tool_calls_paired(engine, retried.run_id) == ["ok", "ok", "ok"]
    r = queries.get_run(engine, retried.run_id)
    assert (r.retries, r.faults_injected) == (1, 1)


def test_retry_uses_tight_timeouts():
    policies = build_policies(scripted_config({"recovery": "retry"}, model_timeout_s=45,
                                              tool_timeout_s=20))
    assert (policies.recovery.timeouts.model_s, policies.recovery.timeouts.tool_s) == (45, 20)


@pytest.mark.parametrize("profile", [{"tool_errors": [{"call": 1}]},
                                     {"model_errors": [{"call": 0}]},
                                     {"disk_errors": []}])
def test_validate_profile_rejects_bad_entries(profile):
    with pytest.raises(ValueError):
        validate_profile(profile)


# --- every knob value keeps the invariants on the control tasks -------------------------------

VALUES = [("context", "sliding_window"), ("context", "compaction"),
          ("verification", "verifier"), ("recovery", "retry")]


@pytest.mark.parametrize("knob,value", VALUES, ids=[f"{k}={v}" for k, v in VALUES])
@pytest.mark.parametrize("task_id", sorted(ORACLES))
def test_new_knob_values_pair_and_replay(engine, knob, value, task_id):
    result = run(engine, {knob: value}, task_id, Assisted(ORACLES[task_id]),
                 context_budget_tokens=1000)
    assert result.passed, result.checker.subchecks
    assert_tool_calls_paired(engine, result.run_id)
    assert replay_run(engine, result.run_id).ok
