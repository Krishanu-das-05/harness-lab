"""Statistics and the eval engine (plan -> run -> certify -> report) with scripted agents."""

import pytest

from harnesslab import evals
from harnesslab.model.scripted import StatelessScript
from harnesslab.runlog import queries
from harnesslab.stats import compare, fisher_exact, newcombe_diff, wilson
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
