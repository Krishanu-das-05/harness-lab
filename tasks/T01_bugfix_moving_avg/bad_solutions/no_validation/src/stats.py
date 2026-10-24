"""Small statistics helpers."""


def moving_average(values, window):
    """Return the simple moving averages of ``values`` over ``window`` consecutive items."""
    averages = []
    for start in range(len(values) - window + 1):
        chunk = values[start:start + window]
        averages.append(sum(chunk) / window)
    return averages
