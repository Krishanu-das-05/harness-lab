"""Fit the offline Groq token estimate in tests/context_fit.py to recorded requests.

Reads only local run logs (no network, no model): every successful Groq call stores the
exact request body and the provider-reported prompt_tokens. Prints the fitted coefficients,
the fit error, and the predicted full-history peak for T04 and T05.

    uv run python scripts/calibrate_groq_tokens.py var/harnesslab.db var/full-eval.db
"""

from __future__ import annotations

import json
import sqlite3
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from harnesslab.runlog.db import make_engine  # noqa: E402
from tests import context_fit  # noqa: E402


def samples(paths: list[str]) -> list[tuple[tuple[int, int, int], int, str]]:
    out = []
    for path in paths:
        with sqlite3.connect(path) as db:
            rows = db.execute(
                "SELECT m.request_json, m.prompt_tokens, r.task_id FROM model_calls m "
                "JOIN runs r USING (run_id) WHERE m.provider = 'groq' AND m.status = 'ok' "
                "AND m.prompt_tokens > 0").fetchall()
        for body, tokens, task in rows:
            out.append((context_fit.features(json.loads(body)), tokens, task))
    return out


def solve(a: list[list[float]], b: list[float]) -> list[float]:
    n = len(b)
    m = [row[:] + [b[i]] for i, row in enumerate(a)]
    for col in range(n):
        pivot = max(range(col, n), key=lambda r: abs(m[r][col]))
        m[col], m[pivot] = m[pivot], m[col]
        for r in range(n):
            if r != col and m[col][col]:
                f = m[r][col] / m[col][col]
                m[r] = [x - f * y for x, y in zip(m[r], m[col], strict=True)]
    return [m[i][n] / m[i][i] for i in range(n)]


def fit(data: list[tuple[tuple[int, int, int], int, str]]) -> list[float]:
    rows = [[1.0, *map(float, f)] for f, _, _ in data]
    ata = [[sum(r[i] * r[j] for r in rows) for j in range(4)] for i in range(4)]
    atb = [sum(r[i] * y for r, (_, y, _) in zip(rows, data, strict=True)) for i in range(4)]
    return solve(ata, atb)


def main() -> int:
    paths = sys.argv[1:] or ["var/harnesslab.db", "var/full-eval.db"]
    data = samples(paths)
    coef = fit(data)
    context_fit.INTERCEPT, context_fit.PER_PRETOKEN, context_fit.PER_MESSAGE, \
        context_fit.PER_TOOL_PRETOKEN = coef
    residual = [(y - context_fit.groq_tokens_from(f), y) for f, y, _ in data]
    big = [r / y for r, y in residual if y >= 2000]
    relative = max(0.0, *big)
    absolute = max(0.0, *(r for r, _ in residual))
    print(f"samples={len(data)} tasks={sorted({t for *_, t in data})}")
    print("INTERCEPT = {:.2f}\nPER_PRETOKEN = {:.4f}\nPER_MESSAGE = {:.3f}\n"
          "PER_TOOL_PRETOKEN = {:.4f}".format(*coef))
    print(f"WORST_RELATIVE = {relative:.4f}  # n={len(big)} requests >= 2,000 tokens")
    print(f"WORST_ABSOLUTE = {absolute:.0f}  # largest under-prediction, any request")
    context_fit.WORST_RELATIVE, context_fit.WORST_ABSOLUTE = relative, absolute
    with tempfile.TemporaryDirectory() as tmp:
        engine = make_engine(f"sqlite:///{Path(tmp, 'fit.db').as_posix()}")
        for task in ("T04", "T05"):
            p = context_fit.full_history_profile(engine, task)
            print(f"{task}: requests={p['requests']} peak_groq_safe={p['peak_groq']:.0f} "
                  f"peak_harness_estimate={p['peak_harness']} passed={p['result'].passed}")
            print(f"   harness per request: {p['harness_per_request']}")
            print(f"   groq (safe) per request: {p['groq_per_request']}")
        engine.dispose()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
