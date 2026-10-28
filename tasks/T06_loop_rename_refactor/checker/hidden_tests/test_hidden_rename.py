import importlib

import pkg.billing
import pkg.billing.core
from pkg.billing.report import order_report

ITEMS = [("a", 2, 1.25), ("b", 3, 0.5)]


def test_new_name_everywhere():
    assert pkg.billing.compute_total(ITEMS) == 4.0
    assert pkg.billing.core.compute_total(ITEMS) == 4.0
    assert "compute_total" in pkg.billing.__all__


def test_no_alias_left():
    assert not hasattr(pkg.billing, "calc_total")
    assert not hasattr(pkg.billing.core, "calc_total")
    assert "calc_total" not in pkg.billing.__all__


def test_callers_still_work():
    assert pkg.billing.apply_discount(ITEMS, 50) == 2.0
    assert order_report(1, ITEMS).endswith("Total: 4.00")


def test_cli_imports_new_name():
    cli = importlib.import_module("pkg.cli")
    assert hasattr(cli, "compute_total")


def test_visible_tests_updated_and_passing():
    visible = importlib.import_module("tests.test_billing")
    tests = [getattr(visible, n) for n in dir(visible) if n.startswith("test_")]
    assert len(tests) >= 3, "visible tests were removed"
    for test in tests:
        test()
