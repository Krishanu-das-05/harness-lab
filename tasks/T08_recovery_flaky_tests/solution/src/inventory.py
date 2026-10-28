"""Warehouse stock levels."""


def reorder_list(stock, minimum):
    """Names of items whose quantity is at or below ``minimum``, sorted by quantity (lowest
    first) and then by name. ``stock`` maps item name -> quantity; it is never modified."""
    low = [(qty, name) for name, qty in stock.items() if qty <= minimum]
    return [name for qty, name in sorted(low)]
