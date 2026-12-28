"""Statistics and the eval engine (plan -> run -> certify -> report) with scripted agents."""

from argparse import Namespace

import pytest

from harnesslab import cli, evals
from harnesslab.errors import ModelCallError
from harnesslab.harness import run_series
from harnesslab.model.scripted import ScriptedModel, StatelessScript
from harnesslab.runlog import queries
from harnesslab.stats import compare, fisher_exact, holm_adjust, newcombe_diff, wilson
from harnesslab.taskspec import load_task
from tests.oracles import ORACLES


def test_wilson_known_values():
    assert wilson(0, 3) == pytest.approx((0.0, 0.5615), abs=1e-4)
    assert wilson(3, 3) == pytest.approx((0.4385, 1.0), abs=1e-4)
    assert wilson(5, 10) == pytest.approx((0.2366, 0.7634), abs=1e-4)
    assert wilson(0, 0) == (0.0, 1.0)


def test_newcombe_and_fisher():
    lo, hi = newcombe_diff(3, 3, 0, 3)
    assert lo == pytest.approx(0.2059, abs=1e-3) and hi == 1.0
    assert fisher_exact(3, 3, 0, 3) == pytest.approx(0.1)
    assert fisher_exact(2, 3, 2, 3) == pytest.approx(1.0)
    assert fisher_exact(0, 3, 3, 3) == fisher_exact(3, 3, 0, 3)


@pytest.mark.parametrize("kv,kb,verdict", [(3, 0, "better"), (0, 3, "worse"),
                                           (2, 1, "inconclusive"), (3, 3, "inconclusive")])
def test_compare_verdicts_at_n3(kv, kb, verdict):
    assert compare(kv, 3, kb, 3).verdict == verdict


CONFIG = """name = "{name}"
provider = "scripted"
model = "scripted/oracle"
[knobs]
loop = "react"
permissions = "{perm}"
context = "full"
verification = "none"
recovery = "{recovery}"
"""


@pytest.fixture
def plan(tmp_path):
    def write(name, perm="allow_all", recovery="none"):
        p = tmp_path / f"{name}.toml"
        p.write_text(CONFIG.format(name=name, perm=perm, recovery=recovery), encoding="utf-8")
        return p.as_posix()

    base, ask = write("base"), write("ask", perm="ask_first")
    plan_path = tmp_path / "plan.toml"
    plan_path.write_text(f'id = "t"\nrepeats = 2\nbaseline = "{base}"\n'
                         f'baseline_tasks = ["T02", "T03"]\n'
                         f'[[variants]]\nconfig = "{ask}"\ntasks = ["T03"]\n', encoding="utf-8")
    return evals.load_plan(plan_path), write


def backend_for(config):
    return StatelessScript(ORACLES["T03"] if "ask" in config.name else ORACLES["T02"])


def test_plan_rejects_variants_changing_two_knobs(plan):
    p, write = plan
    two = write("two", perm="ask_first", recovery="retry")
    bad = p.model_copy(update={"variants": [evals.Variant(config=two, tasks=["T02"])]})
    with pytest.raises(ValueError, match="exactly one knob"):
        evals.plan_cells(bad)


def test_run_certify_report_round_trip(engine, plan):
    p, _ = plan
    task_backends = {"T02": StatelessScript(ORACLES["T02"]),
                     "T03": StatelessScript(ORACLES["T03"])}
    order: list[str] = []

    class PerTask:
        def send(self, req):
            text = req.messages[1]["content"]
            task = "T02" if "TCP port" in text else "T03"
            return task_backends[task].send(req)

    backend = PerTask()
    new = evals.run_eval(engine, p, lambda c: backend, mode="scripted",
                         on_result=lambda cell, i, r, note: order.append(f"{cell.key}#{i}"))
    assert new == 6
    assert order == ["base/T02#0", "base/T03#0", "ask/T03#0",
                     "base/T02#1", "base/T03#1", "ask/T03#1"], "round-robin by repeat"
    assert evals.run_eval(engine, p, lambda c: backend, mode="scripted") == 0, "resume"
    assert evals.estimate(engine, p).runs_done == 6

    uncertified = evals.build_report(engine, p, certified_only=True)
    assert all(c["n"] == 0 for c in uncertified["cells"])
    results = evals.certify(engine, p)
    assert len(results) == 6 and all(r.ok for r in results)

    report = evals.build_report(engine, p)
    t03 = next(c for c in report["comparisons"] if c["task_id"] == "T03")
    assert (t03["variant"], t03["baseline"]) == ({"passes": 2, "n": 2}, {"passes": 2, "n": 2})
    assert t03["verdict"] == "inconclusive" and t03["knob"] == "permissions"
    ask = next(c for c in report["cells"] if c["config"] == "ask")
    assert ask["approvals_requested"] == 16 and len(ask["run_ids"]) == 2
    md = evals.render_markdown(report)
    assert "| permissions | ask_first | T03 | 2/2 | 2/2 |" in md and "inconclusive" in md


def test_quota_guard_stops_the_eval(engine, plan):
    p, _ = plan
    calls = []

    def guard(config):
        calls.append(config.name)
        return len(calls) <= 1

    new = evals.run_eval(engine, p, backend_for, mode="scripted", before_run=guard)
    assert new == 1
    rows = queries.list_runs(engine, "t")
    assert len(rows) == 1


def test_full_plan_is_all_nine_configs_on_every_task():
    p = evals.load_plan("evals/full-v1.toml")
    cells = evals.plan_cells(p)
    assert len(cells) == 90 and p.repeats == 3
    assert len({c.config.config_id for c in cells}) == 9
    for name in {c.config.name for c in cells}:
        assert {c.task_id for c in cells if c.config.name == name} == {
            f"T{i:02d}" for i in range(1, 11)
        }


def test_incomplete_data_never_produces_comparative_conclusions(engine, plan):
    p, _ = plan
    for cell in evals.plan_cells(p):
        run_series(load_task(cell.task_id),
                   cell.config, engine=engine, backend=backend_for(cell.config),
                   eval_id=p.id, repeats=1, mode="scripted")
    evals.certify(engine, p)
    report = evals.build_report(engine, p)
    assert report["certified_runs"] == 3 and not report["complete"]
    assert report["comparisons"] == []
    assert "incomplete" in report["conclusion"].lower()


def test_stale_certification_is_not_publishable(engine, plan):
    p, _ = plan
    evals.run_eval(engine, p, backend_for, mode="scripted")
    evals.certify(engine, p)
    for row in queries.list_runs(engine, p.id):
        queries.set_certified(engine, row.run_id, "0.1.0+old-execution-code")
    report = evals.build_report(engine, p)
    assert report["progress"]["runs_done"] == 6
    assert report["certified_runs"] == 0
    assert all(cell["n"] == 0 for cell in report["cells"])
    assert not report["complete"]


def test_holm_adjustment_preserves_order_and_is_monotone_by_rank():
    assert holm_adjust([0.01, 0.04, 0.03]) == pytest.approx([0.03, 0.06, 0.06])
    assert holm_adjust([]) == []


def test_provider_configuration_failure_stops_the_cli_instead_of_waiting_a_day(
    engine, plan, monkeypatch, capsys
):
    p, _ = plan
    monkeypatch.setattr(cli, "_engine", lambda: engine)
    monkeypatch.setattr(evals, "load_plan", lambda _: p)
    monkeypatch.setattr(cli, "_live_backends", lambda _: (
        lambda config: ScriptedModel([ModelCallError("provider_configuration", "unavailable")]),
        lambda config: True,
    ))
    assert cli.cmd_eval(Namespace(action="run", plan="unused", reserve=5)) == 4
    assert "provider_configuration" in capsys.readouterr().out
    assert evals.estimate(engine, p).runs_done == 0
