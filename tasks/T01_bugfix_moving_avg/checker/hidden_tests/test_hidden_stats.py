import math

import pytest
from src.stats import moving_average


def test_pairs():
    assert moving_average([1, 2, 3, 4], 2) == [1.5, 2.5, 3.5]


def test_full_window_gives_single_mean():
    assert moving_average([2, 4, 6], 3) == [4.0]


def test_window_one_is_identity_as_floats():
    assert moving_average([3, -1, 7], 1) == [3.0, -1.0, 7.0]


def test_window_zero_rejected():
    with pytest.raises(ValueError):
        moving_average([1, 2, 3], 0)


def test_window_larger_than_input_rejected():
    with pytest.raises(ValueError):
        moving_average([1, 2], 3)


def test_empty_input_rejected():
    with pytest.raises(ValueError):
        moving_average([], 1)


def test_floats_and_negatives():
    result = moving_average([0.5, -1.5, 2.0, 4.0], 3)
    assert len(result) == 2
    assert math.isclose(result[0], 1.0 / 3.0)
    assert math.isclose(result[1], 4.5 / 3.0)


def test_input_not_mutated():
    data = [5, 6, 7, 8, 9]
    moving_average(data, 2)
    assert data == [5, 6, 7, 8, 9]
