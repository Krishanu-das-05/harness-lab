"""Scheduling of the resumable full-evaluation runner (no subprocesses, no inference)."""

import importlib.util
from datetime import UTC, datetime
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "resume_eval.py"
spec = importlib.util.spec_from_file_location("resume_eval", SCRIPT)
resume_eval = importlib.util.module_from_spec(spec)
spec.loader.exec_module(resume_eval)


def test_transient_rate_limit_retries_within_the_day_while_budget_remains():
    now = datetime(2026, 1, 1, 10, 0, tzinfo=UTC)
    assert resume_eval.next_attempt(now, remaining=30) == datetime(2026, 1, 1, 11, 0, tzinfo=UTC)


def test_spent_daily_budget_waits_for_the_utc_reset():
    now = datetime(2026, 1, 1, 10, 0, tzinfo=UTC)
    reset = datetime(2026, 1, 2, 0, 5, tzinfo=UTC)
    assert resume_eval.next_attempt(now, remaining=resume_eval.MIN_RETRY_REQUESTS - 1) == reset


def test_hourly_retry_never_skips_past_the_reset():
    now = datetime(2026, 1, 1, 23, 30, tzinfo=UTC)
    assert resume_eval.next_attempt(now, remaining=40) == datetime(2026, 1, 2, 0, 5, tzinfo=UTC)
