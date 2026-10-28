"""Order totals."""


def compute_total(items):
    """Sum of quantity * unit price over (name, quantity, unit_price) items, rounded to cents."""
    return round(sum(qty * price for _name, qty, price in items), 2)


def apply_discount(items, percent):
    """Total after a percentage discount."""
    return round(compute_total(items) * (100 - percent) / 100, 2)


calc_total = compute_total  # backwards compatibility
