"""Loop invariants: every tool call the model requested has exactly one recorded result."""

from collections import Counter
from dataclasses import replace

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from harnesslab.clock import FakeClock
from harnesslab.errors import ModelCallError
from harnesslab.harness import execute_run
from harnesslab.model.gateway import MAX_RATE_LIMIT_RETRIES
from harnesslab.model.scripted import ScriptedModel, reply, script
from harnesslab.runlog.schema import ModelCallRow, ToolCallRow
from harnesslab.state import StopReason
from harnesslab.taskspec import load_task
from harnesslab.tools.registry import ALL_TOOLS
from tests.oracles import BAD_AGENTS, ORACLES


def run(engine, config, task_id, steps):
    return execute_run(load_task(task_id), config, engine=engine,
                       backend=ScriptedModel(steps), mode="scripted")


def assert_tool_calls_paired(engine, run_id: str) -> list[str]:
    """Requested ids == recorded ids, and every request's transcript is paired.

    Returns the recorded tool statuses in order (handy for scenario asserts).
    """
    with Session(engine) as s:
        model_rows = s.scalars(select(ModelCallRow).where(ModelCallRow.run_id == run_id)
                               .order_by(ModelCallRow.seq)).all()
        tool_rows = s.scalars(select(ToolCallRow).where(ToolCallRow.run_id == run_id)
                              .order_by(ToolCallRow.seq)).all()
    requested = Counter(
        tc["id"]
        for row in model_rows if row.status == "ok"
        for tc in row.response_json["choices"][0]["message"].get("tool_calls") or []
    )
    assert requested == Counter(r.tool_call_id for r in tool_rows), "unpaired tool call in log"
    for row in model_rows:
        msgs = row.request_json["messages"]
        for i, msg in enumerate(msgs):
            if msg["role"] == "assistant" and msg.get("tool_calls"):
                ids = [tc["id"] for tc in msg["tool_calls"]]
                answered = [m["tool_call_id"] for m in msgs[i + 1 : i + 1 + len(ids)]
                            if m["role"] == "tool"]
                assert answered == ids, f"unpaired tool call in request seq {row.seq}"
    return [r.status for r in tool_rows]


SCRIPTS = [(f"oracle-{t}", t, s) for t, s in ORACLES.items()] + [
    (f"bad-{t}", t, s) for t, s in BAD_AGENTS.items()
]


@pytest.mark.parametrize("name,task_id,steps", SCRIPTS, ids=[s[0] for s in SCRIPTS])
def test_no_unpaired_tool_calls_in_scripted_runs(engine, config, name, task_id, steps):
    result = run(engine, config, task_id, steps)
    assert_tool_calls_paired(engine, result.run_id)  # raises on any unpaired call


def test_tool_crash_stops_run_and_pairs_remaining_calls(engine, config, monkeypatch):
    def boom(sb, args, timeout):
        raise RuntimeError("disk on fire")

    monkeypatch.setitem(ALL_TOOLS, "read_file", replace(ALL_TOOLS["read_file"], fn=boom))
    steps = script(reply(calls=[("list_dir", {}), ("read_file", {"path": "README.md"}),
                                ("search", {"pattern": "port"})]))
    result = run(engine, config, "T02", steps)
    assert (result.stop_reason, result.error_kind) == (StopReason.TOOL_ERROR_FATAL,
                                                       "RuntimeError")
    assert assert_tool_calls_paired(engine, result.run_id) == ["ok", "error", "not_executed"]
    assert not result.passed


def test_calls_after_finish_are_not_executed(engine, config):
    steps = script(reply(calls=[("finish", {"answer": "9443"}),
                                ("read_file", {"path": "README.md"})]))
    result = run(engine, config, "T02", steps)
    assert result.stop_reason == StopReason.FINAL_ANSWER and result.passed
    assert assert_tool_calls_paired(engine, result.run_id) == ["ok", "not_executed"]


def test_token_budget_stops_and_skips_pending_calls(engine, config):
    steps = script(reply(calls=[("read_file", {"path": "README.md"})], prompt_tokens=149_000,
                         completion_tokens=2_000),
                   reply(calls=[("finish", {"answer": "9443"})]))
    result = run(engine, config, "T02", steps)
    assert result.stop_reason == StopReason.MAX_TOKENS_BUDGET
    assert result.metrics["model_calls"] == 1, "no model call after the cap trips"
    assert assert_tool_calls_paired(engine, result.run_id) == ["not_executed"]


def test_cost_budget_stops(engine, config):
    steps = script(reply(calls=[("read_file", {"path": "README.md"})], cost=0.02))
    result = run(engine, config, "T02", steps)
    assert result.stop_reason == StopReason.MAX_COST_BUDGET
    assert assert_tool_calls_paired(engine, result.run_id) == ["not_executed"]


def test_missing_usage_falls_back_to_estimate(engine, config):
    result = run(engine, config, "T02", ORACLES["T02"])  # scripted usage reports 0 tokens
    assert result.metrics["total_tokens"] > 0


def test_rate_limit_retries_are_bounded(engine, config):
    limited = ModelCallError("rate_limited", "slow down", http_status=429, retry_after=1)
    clock = FakeClock()
    result = execute_run(load_task("T02"), config, engine=engine,
                         backend=ScriptedModel([limited] * 10), mode="scripted", clock=clock)
    assert (result.stop_reason, result.error_kind) == (StopReason.MODEL_ERROR, "rate_limited")
    assert result.metrics["model_calls"] == 1 + MAX_RATE_LIMIT_RETRIES == 4
    assert len(clock.sleeps) == MAX_RATE_LIMIT_RETRIES


def test_malformed_arguments_are_paired(engine, config):
    steps = script(reply(calls=[("read_file", "{not json"), ("read_file", {"path": "x"})]),
                   reply(calls=[("finish", {"answer": "9443"})]))
    result = run(engine, config, "T02", steps)
    assert assert_tool_calls_paired(engine, result.run_id) == ["error", "error", "ok"]
