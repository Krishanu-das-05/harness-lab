"""Small statistics helpers."""


def moving_average(values, window):
    """Return the simple moving averages of ``values`` over ``window`` consecutive items.

    The result has ``len(values) - window + 1`` elements; element ``i`` is the mean of
    ``values[i:i + window]``. Raises ``ValueError`` if ``window`` is smaller than 1 or
    larger than ``len(values)`` (this includes an empty ``values``). The input list is
    never modified.
    """
    if window < 1 or window > len(values):
        raise ValueError("window must be between 1 and len(values)")
    averages = []
    for start in range(len(values) - window + 1):
        chunk = values[start:start + window]
        averages.append(sum(chunk) / window)
    return averages
