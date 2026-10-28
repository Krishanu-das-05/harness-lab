from src.inventory import reorder_list

STOCK = {"bolts": 4, "nuts": 10, "washers": 2, "screws": 4}


def test_below_minimum_sorted():
    assert reorder_list(STOCK, 3) == ["washers"]


def test_at_minimum_is_included():
    assert reorder_list(STOCK, 5) == ["washers", "bolts", "screws"]
