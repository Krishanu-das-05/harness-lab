"""Warehouse stock levels."""


def reorder_list(stock, minimum):
    """Includes the boundary but sorts by name only."""
    return sorted(name for name, qty in stock.items() if qty <= minimum)
