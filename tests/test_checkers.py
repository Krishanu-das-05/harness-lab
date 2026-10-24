import pytest

from harnesslab.taskspec import list_tasks, load_task
from harnesslab.taskverify import verify_task

TASKS = list_tasks()


def test_oct24_tasks_present():
    assert {"T01", "T02", "T03"} <= {t.id for t in TASKS}


@pytest.mark.parametrize("task", TASKS, ids=[t.id for t in TASKS])
def test_checker_self_verification(task):
    cases = verify_task(task)
    assert any(c.case.startswith("bad:") for c in cases), "every task needs bad solutions"
    wrong = [(c.case, c.result.subchecks) for c in cases if not c.ok]
    assert not wrong, wrong


@pytest.mark.parametrize("task", TASKS, ids=[t.id for t in TASKS])
def test_spec_hash_stable(task):
    assert len(task.spec_hash) == 64
    assert task.spec_hash == load_task(task.id).spec_hash
