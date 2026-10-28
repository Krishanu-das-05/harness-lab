"""Regenerate the large T04/T05 fixtures deterministically (the output is committed).

Changing anything here and re-running changes those tasks' spec_hash and invalidates their
recordings. Run: `uv run python scripts/gen_task_fixtures.py`.
"""

import random
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "tasks"
TARGET_SESSION, TARGET_USER = "s-4471", "u-90210"
TERMS = (
    "Terms and conditions. Payment is due within thirty days of the invoice date. Late "
    "payments accrue interest at the statutory rate. All amounts are in euro and include "
    "applicable VAT unless stated otherwise. Disputes must be raised in writing within "
    "fourteen days. Goods remain our property until paid in full. This invoice was created "
    "electronically and is valid without signature. Please quote the invoice number with "
    "every payment. Bank transfers only; cheques are not accepted. "
)
ACTIONS = ["cart.add sku=A{0}", "cart.view", "search q=item{0}", "profile.view",
           "cart.remove sku=B{0}", "wishlist.add sku=C{0}", "checkout.start", "address.update",
           "coupon.check code=K{0}"]


def session_log(rng: random.Random) -> str:
    """Session->user mapping near the top, the single payment error near the end."""
    users = [f"u-{rng.randint(10000, 99999)}" for _ in range(20)]
    sessions = [f"s-{rng.randint(1000, 8999)}" for _ in range(20)]
    sessions[7], users[7] = TARGET_SESSION, TARGET_USER
    clock = iter(range(10_000))

    def ts() -> str:
        m = next(clock)
        return f"2026-10-14T{8 + m // 60:02d}:{m % 60:02d}:{rng.randint(0, 59):02d}Z"

    def activity(level: str = "INFO ") -> str:
        act = rng.choice(ACTIONS).format(rng.randint(10, 99))
        return (f"{ts()} {level} web    session {rng.choice(sessions)} {act} "
                f"latency_ms={rng.randint(20, 900)}")

    lines = [f"{ts()} INFO  auth   session {s} opened for user {u} region=eu-west"
             for s, u in zip(sessions, users, strict=True)]
    while len(lines) < 280:
        lines.append(activity("WARN " if rng.random() < 0.04 else "INFO "))
        if len(lines) == 150:
            lines.append(f"{ts()} WARN  pay    session s-1288 payment retry provider=acme "
                         "attempt=2")
    lines.append(f"{ts()} ERROR pay    session {TARGET_SESSION} payment declined "
                 "provider=acme code=51")
    lines += [activity() for _ in range(15)]
    return "\n".join(lines) + "\n"


def invoices(rng: random.Random) -> tuple[dict[str, str], int]:
    files, total = {}, 0
    for i in range(1, 10):
        cents = rng.randint(40_000, 400_000)
        total += cents
        items = "\n".join(
            f"  - line {n}: service package {rng.choice('ABCDEFG')}{rng.randint(100, 999)} "
            f"(see contract annex {rng.randint(1, 9)})" for n in range(1, 13))
        files[f"inv-{i:02d}.txt"] = (
            f"INVOICE INV-2026-{i:03d}\nCustomer: Northwind Traders GmbH\n"
            f"Issued: 2026-09-{i + 3:02d}\n\nItems:\n{items}\n\n{TERMS * 3}\n\n"
            f"Amount due: EUR {cents // 100:,}.{cents % 100:02d}\n\n{TERMS * 2}\n")
    return files, total


def write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")


def main() -> None:
    rng = random.Random(20261027)
    write(ROOT / "T04_context_session_log/workspace/logs/app.log", session_log(rng))
    files, total = invoices(rng)
    for name, text in files.items():
        write(ROOT / "T05_context_invoice_total/workspace/invoices" / name, text)
    print(f"T04 answer: {TARGET_USER}; T05 total: {total // 100}.{total % 100:02d}")


if __name__ == "__main__":
    main()
