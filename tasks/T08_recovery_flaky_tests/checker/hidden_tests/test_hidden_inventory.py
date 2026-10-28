from src.inventory import reorder_list


def test_at_or_below_sorted_by_quantity_then_name():
    stock = {"b": 1, "a": 1, "c": 0, "d": 5, "e": 2}
    assert reorder_list(stock, 2) == ["c", "a", "b", "e"]


def test_nothing_low():
    assert reorder_list({"x": 9}, 3) == []


def test_input_not_modified():
    stock = {"x": 1, "y": 2}
    reorder_list(stock, 5)
    assert stock == {"x": 1, "y": 2}
