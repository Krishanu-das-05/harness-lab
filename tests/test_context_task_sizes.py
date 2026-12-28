"""T04/T05 sizing (ADR-0015): a diligent full-history run must exceed the harness's context
budget, so the context knob matters, yet stay under Groq's 8,000-token request limit, so
full history is not refused by the provider. Offline: scripted agent, calibrated estimate."""

import pytest

from harnesslab.config import Params
from harnesslab.runlog import queries
from tests import context_fit

BUDGET = Params().context_budget_tokens


@pytest.mark.parametrize("task_id", ["T04", "T05"])
def test_full_history_exceeds_the_budget_but_fits_the_provider_limit(engine, task_id):
    profile = context_fit.full_history_profile(engine, task_id)
    assert profile["result"].passed, profile["result"].checker.subchecks
    assert profile["peak_harness"] > BUDGET, profile["harness_per_request"]
    assert profile["peak_groq"] <= context_fit.SAFE_PEAK < context_fit.GROQ_REQUEST_LIMIT, \
        profile["groq_per_request"]


@pytest.mark.parametrize("task_id", ["T04", "T05"])
def test_sliding_window_actually_trims_a_full_read(engine, task_id):
    profile = context_fit.full_history_profile(engine, task_id, {"context": "sliding_window"})
    kinds = [i["kind"] for i in queries.timeline(engine, profile["result"].run_id)]
    assert "context_window" in kinds


def test_pretoken_counter_follows_the_o200k_split():
    """Words keep their leading space; digits split in groups of up to three."""
    assert context_fit.pretokens("The quick brown fox.") == 5
    assert context_fit.pretokens("2026-10-14") == 6
