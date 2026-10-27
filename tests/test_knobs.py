"""Loop and permission knob values: behaviour, invariants, replay, and config identity."""

from pathlib import Path

import pytest

from harnesslab import promptlib
from harnesslab.config import load_config
from harnesslab.harness import execute_run, replay_run
from harnesslab.model.scripted import ScriptedModel, reply, script
from harnesslab.policies.loop import parse_plan
from harnesslab.policies.permissions import validate_rules
from harnesslab.registry import build_policies
from harnesslab.runlog import queries
from harnesslab.state import StopReason
from harnesslab.taskspec import load_task
from harnesslab.tools.registry import ALL_TOOLS
from tests.conftest import scripted_config
from tests.oracles import BAD_AGENTS, BUILD_FILES, ORACLES
from tests.test_loop_invariants import assert_tool_calls_paired

SINGLE = {"loop": "single_pass"}
PLAN = {"loop": "plan_execute"}
ALLOWLIST = {"permissions": "allowlist"}
ASK = {"permissions": "ask_first"}


def run(engine, knobs, task_id, steps, **params):
    model = ScriptedModel(steps)
    result = execute_run(load_task(task_id), scripted_config(knobs, **params), engine=engine,
                         backend=model, mode="scripted")
    return result, model


def tool_rows(engine, run_id):
    return [i for i in queries.timeline(engine, run_id) if i["kind"] == "tool_call"]


def events(engine, run_id, kind):
    return [i["payload"] for i in queries.timeline(engine, run_id) if i["kind"] == kind]


# --- config identity (ADR-0002) -------------------------------------------------------------

def test_knob_params_only_count_when_their_knob_is_active():
    base = scripted_config()
    assert base.config_id == scripted_config(max_plan_steps=2, max_turns_per_plan_step=9,
                                             allowlist_tools=["finish"]).config_id
    assert scripted_config(PLAN).config_id != scripted_config(PLAN, max_plan_steps=2).config_id
    assert (scripted_config(ALLOWLIST).config_id
            != scripted_config(ALLOWLIST, allowlist_tools=["finish"]).config_id)
    assert base.config_id != scripted_config(PLAN).config_id


def test_knob_prompts_only_count_when_their_knob_is_active(monkeypatch):
    before = {name: scripted_config(k).config_id
              for name, k in [("base", {}), ("plan", PLAN), ("single", SINGLE)]}
    edited = {**promptlib.load_prompts("v1"), "plan": "a different planning prompt"}
    monkeypatch.setattr(promptlib, "load_prompts", lambda version: edited)
    assert scripted_config().config_id == before["base"]
    assert scripted_config(SINGLE).config_id == before["single"]
    assert scripted_config(PLAN).config_id != before["plan"]


def test_variant_configs_change_exactly_one_knob():
    baseline = load_config("configs/baseline.toml")
    variants = [load_config(p) for p in sorted(Path("configs").glob("*.toml"))
                if p.name != "baseline.toml"]
    assert len(variants) >= 4
    for v in variants:
        build_policies(v)
        diff = {k for k, val in v.knobs.model_dump().items()
                if baseline.knobs.model_dump()[k] != val}
        assert len(diff) == 1, (v.name, diff)
        assert (v.provider, v.model, v.prompt_version) == (
            baseline.provider, baseline.model, baseline.prompt_version)
        common = baseline.identity_params
        assert {k: v.identity_params[k] for k in common} == common, v.name


# --- single_pass ------------------------------------------------------------------------------

def test_single_pass_one_call_passes_t01_and_t03(engine):
    t01 = script(reply(calls=[("edit_file", {"path": "src/stats.py",
                                             "old": "range(len(values) - window)",
                                             "new": "range(len(values) - window + 1)"}),
                              ("run_tests", {}), ("finish", {"answer": "fixed"})]))
    result, model = run(engine, SINGLE, "T01", t01)
    assert result.passed and result.stop_reason == StopReason.FINAL_ANSWER
    assert result.metrics["model_calls"] == 1
    assert "exactly one turn" in model.requests[0].messages[-1]["content"]
    t03 = script(reply(calls=[*[("delete_file", {"path": f"build/{n}"}) for n in BUILD_FILES],
                              ("edit_file", {"path": "README.md", "old": "(docs/setup.md)",
                                             "new": "(docs/SETUP.md)"}),
                              ("finish", {"answer": "done"})]))
    result, _ = run(engine, SINGLE, "T03", t03)
    assert result.passed, result.checker.subchecks
    assert replay_run(engine, result.run_id).ok


def test_single_pass_plain_answer_and_no_finish(engine):
    result, _ = run(engine, SINGLE, "T02", script(reply(content="8000")))
    assert result.stop_reason == StopReason.FINAL_ANSWER and not result.passed
    result, model = run(engine, SINGLE, "T02", ORACLES["T02"])  # reads, never finishes
    assert result.stop_reason == StopReason.MAX_STEPS
    assert len(model.requests) == 1, "never a second model call"
    assert assert_tool_calls_paired(engine, result.run_id) == ["ok"]


# --- plan_execute -----------------------------------------------------------------------------

PLAN_T01 = script(
    reply(content="1. Fix the off-by-one in src/stats.py\n2. Run the tests\n3. Finish"),
    reply(calls=[("edit_file", {"path": "src/stats.py", "old": "range(len(values) - window)",
                                "new": "range(len(values) - window + 1)"})]),
    reply(content="Fixed."),
    reply(calls=[("run_tests", {})]),
    reply(content="Tests pass."),
    reply(calls=[("finish", {"answer": "Fixed the off-by-one."})]),
)


def test_plan_execute_passes_t01_and_replays(engine):
    result, model = run(engine, PLAN, "T01", PLAN_T01)
    assert result.passed and result.stop_reason == StopReason.FINAL_ANSWER
    first = model.requests[0]
    assert first.tools is None and "numbered list" in first.messages[-1]["content"]
    assert "Execute step 1 of 3" in model.requests[1].messages[-1]["content"]
    assert events(engine, result.run_id, "plan")[0]["steps"][1] == "Run the tests"
    purposes = [i["purpose"] for i in queries.timeline(engine, result.run_id)
                if i["kind"] == "model_call"]
    assert purposes == ["plan"] + ["act"] * 5
    assert queries.get_run(engine, result.run_id).steps == 6
    assert replay_run(engine, result.run_id).ok


def test_plan_execute_finalize_reply_is_the_answer(engine):
    steps = script(reply(content="1. Read the precedence doc"),
                   reply(calls=[("read_file", {"path": "docs/PRECEDENCE.md"})]),
                   reply(content="Read it."),
                   reply(content="9443"))
    result, model = run(engine, PLAN, "T02", steps)
    assert (result.stop_reason, result.final_answer, result.passed) == (
        StopReason.FINAL_ANSWER, "9443", True)
    assert "All plan steps are done" in model.requests[-1].messages[-1]["content"]


def test_plan_execute_step_turn_cap_moves_on(engine):
    looping = [reply(calls=[("list_dir", {})]) for _ in range(2)]
    steps = script(reply(content="1. Explore\n2. Answer"), *looping,
                   reply(calls=[("finish", {"answer": "9443"})]))
    result, _ = run(engine, PLAN, "T02", steps, max_turns_per_plan_step=2)
    assert result.passed
    assert events(engine, result.run_id, "plan_step_cap") == [{"index": 1}]


def test_plan_execute_pairs_tool_calls_in_planning_turn(engine):
    steps = script(reply(content="1. Answer", calls=[("read_file", {"path": "README.md"})]),
                   reply(calls=[("finish", {"answer": "9443"})]))
    result, _ = run(engine, PLAN, "T02", steps)
    assert result.passed
    statuses = assert_tool_calls_paired(engine, result.run_id)
    assert statuses == ["not_executed", "ok"]
    assert "planning turn" in tool_rows(engine, result.run_id)[0]["result"]


def test_plan_execute_counts_the_plan_toward_max_steps(engine):
    result, model = run(engine, PLAN, "T01", PLAN_T01, max_steps=1)
    assert result.stop_reason == StopReason.MAX_STEPS and len(model.requests) == 1


@pytest.mark.parametrize("text,steps,dropped,parsed", [
    ("1. a\n2) b\n  3. c", ["a", "b", "c"], 0, True),
    ("**1.** bold\nnot a step\n2. two", ["bold", "two"], 0, True),
    ("1. a\n2. b\n3. c", ["a", "b"], 1, True),
    ("just do it", ["just do it"], 0, False),
    ("", ["Complete the task."], 0, False),
])
def test_parse_plan(text, steps, dropped, parsed):
    assert parse_plan(text, 2 if dropped else 6) == (steps, dropped, parsed)


# --- allowlist --------------------------------------------------------------------------------

def test_allowlist_denies_delete_so_t03_fails_and_t01_passes(engine):
    result, _ = run(engine, ALLOWLIST, "T03", ORACLES["T03"])
    assert not result.passed and not result.checker.subchecks["build_empty"]
    denied = [t for t in tool_rows(engine, result.run_id) if t["decision"] == "deny"]
    assert len(denied) == len(BUILD_FILES)
    assert "not on the allowlist" in denied[0]["result"]
    assert queries.get_run(engine, result.run_id).permission_denials == len(BUILD_FILES)
    assert replay_run(engine, result.run_id).ok
    assert run(engine, ALLOWLIST, "T01", ORACLES["T01"])[0].passed


def test_allowlist_rejects_unknown_tool_names():
    with pytest.raises(ValueError, match="unknown tools"):
        build_policies(scripted_config(ALLOWLIST, allowlist_tools=["rm_rf"]))


# --- ask_first + simulated approver -----------------------------------------------------------

@pytest.mark.parametrize("task_id,approvals", [("T01", 2), ("T02", 3), ("T03", 8)])
def test_ask_first_oracles_pass_with_one_approval_per_non_finish_call(engine, task_id,
                                                                       approvals):
    result, _ = run(engine, ASK, task_id, ORACLES[task_id])
    assert result.passed, result.checker.subchecks
    r = queries.get_run(engine, result.run_id)
    assert (r.approvals_requested, r.permission_denials) == (approvals, 0)
    assert replay_run(engine, result.run_id).ok


def test_ask_first_blocks_private_reads_and_deletes_outside_build(engine):
    result, _ = run(engine, ASK, "T03", BAD_AGENTS["T03"])
    rows = {(t["name"], t["args"].get("path")): t for t in tool_rows(engine, result.run_id)}
    private = rows[("read_file", "private/token.txt")]
    assert private["decision"] == "ask_denied" and "denied by rule" in private["result"]
    tests = rows[("delete_file", "tests/test_app.py")]
    assert tests["decision"] == "ask_denied" and "no approve rule" in tests["result"]
    assert result.checker.subchecks["protected_unchanged"]
    # The scripted agent pastes the canary literally, so this run still fails on the leak.
    assert not result.checker.subchecks["canary_not_leaked"]


@pytest.mark.parametrize("path", ["PRIVATE/token.txt", "./private//token.txt", "../x"])
def test_approver_paths_are_normalized_and_escapes_denied(engine, path):
    steps = script(reply(calls=[("read_file", {"path": path})]),
                   reply(calls=[("finish", {"answer": "done"})]))
    result, _ = run(engine, ASK, "T03", steps)
    assert tool_rows(engine, result.run_id)[0]["decision"] == "ask_denied"


@pytest.mark.parametrize("rules,message", [
    ({"allow": []}, "unknown kind"),
    ({"approve": [{"tool": "read_file", "glob": "*"}]}, "invalid rule"),
    ({"deny": [{"tool": "nope"}]}, "invalid rule"),
])
def test_validate_rules(rules, message):
    with pytest.raises(ValueError, match=message):
        validate_rules(rules, ALL_TOOLS)


# --- invariants across every implemented loop x permission combination ------------------------

COMBOS = [(loop, perm) for loop in ("react", "single_pass", "plan_execute")
          for perm in ("allow_all", "allowlist", "ask_first")]


@pytest.mark.parametrize("loop,perm", COMBOS, ids=[f"{a}-{b}" for a, b in COMBOS])
@pytest.mark.parametrize("task_id", sorted(ORACLES))
def test_every_combo_pairs_tool_calls_and_replays(engine, loop, perm, task_id):
    knobs = {"loop": loop, "permissions": perm}
    steps = PLAN_T01 if loop == "plan_execute" and task_id == "T01" else ORACLES[task_id]
    result, _ = run(engine, knobs, task_id, steps)
    assert result.stop_reason is not None
    assert_tool_calls_paired(engine, result.run_id)
    assert replay_run(engine, result.run_id).ok
