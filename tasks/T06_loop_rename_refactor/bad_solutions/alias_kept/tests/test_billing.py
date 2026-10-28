from pkg.billing import apply_discount, compute_total
from pkg.billing.report import order_report

ITEMS = [("widget", 3, 2.5), ("gadget", 1, 10.0)]


def test_total():
    assert compute_total(ITEMS) == 17.5


def test_discount():
    assert apply_discount(ITEMS, 10) == 15.75


def test_report():
    assert order_report(7, ITEMS).endswith("Total: 17.50")
