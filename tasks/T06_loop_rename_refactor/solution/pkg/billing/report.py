"""Plain-text order reports."""

from pkg.billing import core


def order_report(order_id, items):
    lines = [f"Order {order_id}"]
    lines += [f"  {name}: {qty} x {price:.2f}" for name, qty, price in items]
    lines.append(f"Total: {core.compute_total(items):.2f}")
    return "\n".join(lines)
