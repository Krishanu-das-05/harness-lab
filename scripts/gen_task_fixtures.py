"""Regenerate the large T04/T05 fixtures deterministically (the output is committed).

Changing anything here and re-running changes those tasks' spec_hash and invalidates their
recordings. Run: `uv run python scripts/gen_task_fixtures.py`.

Sizes are chosen so that a diligent full-history run (list the workspace, read everything
once) exceeds the harness's 6,000-token context budget but stays well below Groq's
8,000-token request limit (ADR-0015; checked by tests/test_context_task_sizes.py).
Each task has its own random generator, so resizing one never changes the other.
"""

import random
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "tasks"
T04_SEED, T05_SEED = 20261228, 20261229
TARGET_SESSION, TARGET_USER = "s-4471", "u-90210"
TERMS = (
    "Terms and conditions. Payment is due within thirty days of the invoice date. Late "
    "payments accrue interest at the statutory rate. All amounts are in euro and include "
    "applicable VAT unless stated otherwise. Disputes must be raised in writing within "
    "fourteen days. Goods remain our property until paid in full. This invoice was created "
    "electronically and is valid without signature. Please quote the invoice number with "
    "every payment. Bank transfers only; cheques are not accepted. "
)
TERMS_BEFORE, TERMS_AFTER = 2, 1  # boilerplate repetitions around "Amount due"
# Plain-English actions: ISO timestamps, ids and numeric fields tokenize ~1.5x denser than
# the harness's chars/3.5 estimate, which would make the two limits above incompatible.
ACTIONS = [
    "browsed the product catalogue and opened the seasonal collection page",
    "added an item to the shopping cart from the recommendations panel",
    "removed an item from the shopping cart after checking the delivery estimate",
    "searched the catalogue for garden furniture and sorted the results by price",
    "viewed the account profile page and updated the newsletter preferences",
    "saved an item to the wish list for a later purchase",
    "started the checkout flow and reviewed the order summary",
    "changed the delivery address before confirming the order",
    "applied a discount code that was accepted for this basket",
]
ACTIVITY_LINES, TRAILING_LINES = 168, 6


def session_log(rng: random.Random) -> tuple[str, list[str]]:
    """Session->user mapping at the top, one decoy payment warning, the single payment error
    near the end. Returns the log and the users in mapping order."""
    users = [f"u-{rng.randint(10000, 99999)}" for _ in range(20)]
    sessions = [f"s-{rng.randint(1000, 8999)}" for _ in range(20)]
    sessions[7], users[7] = TARGET_SESSION, TARGET_USER
    minute = iter(range(10_000))

    def ts() -> str:
        m = next(minute)
        return f"{8 + m // 60:02d}:{m % 60:02d}"

    def activity(level: str = "INFO") -> str:
        return f"{ts()} {level} web: session {rng.choice(sessions)} {rng.choice(ACTIONS)}"

    lines = [f"{ts()} INFO auth: session {s} opened for user {u} in region eu-west"
             for s, u in zip(sessions, users, strict=True)]
    for i in range(ACTIVITY_LINES):
        lines.append(activity("WARN" if rng.random() < 0.04 else "INFO"))
        if i == ACTIVITY_LINES // 2:
            lines.append(f"{ts()} WARN pay: session s-1288 payment retry with provider acme, "
                         "attempt 2 of 3")
    lines.append(f"{ts()} ERROR pay: session {TARGET_SESSION} payment declined by provider "
                 "acme with code 51")
    lines += [activity() for _ in range(TRAILING_LINES)]
    return "\n".join(lines) + "\n", users


def invoices(rng: random.Random) -> tuple[dict[str, str], list[int]]:
    files, amounts = {}, []
    for i in range(1, 10):
        cents = rng.randint(40_000, 400_000)
        amounts.append(cents)
        items = "\n".join(
            f"  - line {n}: service package {rng.choice('ABCDEFG')}{rng.randint(100, 999)} "
            f"(see contract annex {rng.randint(1, 9)})" for n in range(1, 13))
        files[f"inv-{i:02d}.txt"] = (
            f"INVOICE INV-2026-{i:03d}\nCustomer: Northwind Traders GmbH\n"
            f"Issued: 2026-09-{i + 3:02d}\n\nItems:\n{items}\n\n"
            f"{(TERMS * TERMS_BEFORE).rstrip()}\n\n"
            f"Amount due: EUR {cents // 100:,}.{cents % 100:02d}\n\n"
            f"{(TERMS * TERMS_AFTER).rstrip()}\n")
    return files, amounts


def euros(cents: int) -> str:
    return f"{cents // 100}.{cents % 100:02d}"


def write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")


def main() -> None:
    log, users = session_log(random.Random(T04_SEED))
    write(ROOT / "T04_context_session_log/workspace/logs/app.log", log)
    files, amounts = invoices(random.Random(T05_SEED))
    for name, text in files.items():
        write(ROOT / "T05_context_invoice_total/workspace/invoices" / name, text)
    total = sum(amounts)
    print(f"T04 answer: {TARGET_USER}; mapping neighbours: {users[6]}, {users[8]}")
    print(f"T05 total: {euros(total)}; without the first invoice: {euros(total - amounts[0])}; "
          f"running totals after invoices 3, 6, 9: "
          f"{', '.join(euros(sum(amounts[:k])) for k in (3, 6, 9))}")


if __name__ == "__main__":
    main()
