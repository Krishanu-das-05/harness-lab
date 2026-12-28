"""Groq free-plan behaviour: request-size refusals, token pacing, account redaction, ledgers.

All traffic goes through httpx.MockTransport; nothing here touches the network.
"""

import httpx
import pytest

from harnesslab.clock import FakeClock
from harnesslab.errors import ModelCallError
from harnesslab.model.http_chat import HttpChatClient, parse_duration, redact_accounts
from harnesslab.model.providers import get_provider
from harnesslab.model.quota import ledger_path, provider_budget
from harnesslab.model.scripted import reply
from harnesslab.outcomes import failure_type
from harnesslab.runlog.schema import RunRow
from harnesslab.types import ModelRequest

FAKE_KEY = "FAKE-KEY-FOR-TESTING"
FAKE_ORG = "org_" + "FAKEORGFORTESTING01"
TOO_LARGE = {"error": {"type": "tokens", "code": "rate_limit_exceeded", "message": (
    f"Request too large for model `openai/gpt-oss-120b` in organization `{FAKE_ORG}` service "
    "tier `on_demand` on tokens per minute (TPM): Limit 8000, Requested 9139")}}


def groq_client(handler, clock=None) -> HttpChatClient:
    return HttpChatClient(get_provider("groq"), "openai/gpt-oss-120b", api_key=FAKE_KEY,
                          clock=clock or FakeClock(), transport=httpx.MockTransport(handler))


def request(text: str = "q") -> ModelRequest:
    return ModelRequest("openai/gpt-oss-120b", [{"role": "user", "content": text}])


@pytest.mark.parametrize("status", [413, 429])
def test_oversized_request_is_its_own_outcome_and_hides_the_organization(status):
    client = groq_client(lambda r: httpx.Response(status, json=TOO_LARGE))
    with pytest.raises(ModelCallError) as exc:
        client.send(request())
    assert exc.value.kind == "request_too_large" and not exc.value.is_infra
    assert FAKE_ORG not in str(exc.value) and FAKE_ORG not in str(exc.value.body)
    assert "[REDACTED]" in exc.value.body["error"]["message"]


def test_ordinary_tpm_429_stays_a_retried_infra_rate_limit():
    body = {"error": {"message": "Rate limit reached on tokens per minute (TPM). Try again."}}
    client = groq_client(lambda r: httpx.Response(429, json=body, headers={"retry-after": "4"}))
    with pytest.raises(ModelCallError) as exc:
        client.send(request())
    assert exc.value.kind == "rate_limited" and exc.value.retry_after == 4.0


def test_daily_token_exhaustion_stops_as_quota_not_as_a_task_failure():
    body = {"error": {"message": "Rate limit reached on tokens per day (TPD): Limit 200000"}}
    client = groq_client(lambda r: httpx.Response(429, json=body))
    with pytest.raises(ModelCallError) as exc:
        client.send(request())
    assert exc.value.kind == "quota_exhausted"


def test_pacer_waits_for_the_token_window_instead_of_provoking_a_429():
    clock = FakeClock(start=100.0)
    headers = {"x-ratelimit-remaining-tokens": "50", "x-ratelimit-reset-tokens": "7.5s"}
    client = groq_client(lambda r: httpx.Response(200, json=reply("ok"), headers=headers), clock)
    client.send(request())
    clock.sleeps.clear()
    client.send(request("x" * 2000))  # ~570 estimated tokens > 50 remaining
    assert any(abs(s - 7.5) < 1e-6 for s in clock.sleeps)
    clock.sleeps.clear()
    headers["x-ratelimit-remaining-tokens"] = "7000"
    client.send(request())
    client.send(request("x" * 2000))
    assert not any(s > 6.1 for s in clock.sleeps), "only RPM spacing when tokens remain"


@pytest.mark.parametrize("text,seconds", [
    ("7.66s", 7.66), ("2m59.56s", 179.56), ("450ms", 0.45), ("1h2m3s", 3723.0),
    ("", None), ("soon", None), (None, None),
])
def test_reset_header_durations(text, seconds):
    assert parse_duration(text) == (pytest.approx(seconds) if seconds is not None else None)


def test_account_identifiers_are_redacted_recursively():
    raw = {"error": {"metadata": {"raw": "Not found for account 'FAKE-ACCOUNT-ID'"}},
           "list": [f"in organization `{FAKE_ORG}`"]}
    redacted = str(redact_accounts(raw))
    assert "FAKE-ACCOUNT-ID" not in redacted and FAKE_ORG not in redacted


def test_each_provider_has_its_own_free_plan_ledger(tmp_path):
    base = tmp_path / "request-budget.sqlite3"
    assert ledger_path(base, "openrouter") == base
    assert ledger_path(base, "groq").name == "request-budget-groq.sqlite3"
    groq = provider_budget(base, get_provider("groq"), reserve=5)
    assert groq.limit == 95 and groq.path.name == "request-budget-groq.sqlite3"
    assert provider_budget(base, get_provider("openrouter"), reserve=5).limit == 45
    with pytest.raises(ValueError):
        provider_budget(base, get_provider("groq"), reserve=100)


def malformed(code: str, generation: str) -> dict:
    return {"error": {"message": "Tool call validation failed", "type": "invalid_request_error",
                      "code": code, "failed_generation": generation}}


def test_rejected_tool_call_reaches_the_harness_as_an_ordinary_tool_call():
    body = malformed("tool_use_failed", '{"name": "commentary", "arguments": {"answer": "9443"}}')
    resp = groq_client(lambda r: httpx.Response(400, json=body)).send(request())
    [call] = resp.tool_calls
    assert (call.name, call.arguments, call.parse_error) == ("commentary", {"answer": "9443"}, None)
    assert resp.raw["harness_normalized"]["error"]["code"] == "tool_use_failed"


def test_unparseable_output_becomes_a_malformed_tool_call_not_a_fatal_error():
    body = malformed("output_parse_failed", "We need the effective port. " * 200)
    resp = groq_client(lambda r: httpx.Response(400, json=body)).send(request())
    [call] = resp.tool_calls
    assert call.name == "invalid_tool_call" and call.parse_error
    assert len(call.raw_arguments) <= 2000
    assert resp.usage.prompt_tokens == resp.usage.completion_tokens == 0


def test_normalized_responses_replay_through_the_shared_parser():
    from harnesslab.model.parsing import parse_chat_response

    body = malformed("tool_use_failed", '[{"name": "read_file", "arguments": {"path": "a"}}]')
    live = groq_client(lambda r: httpx.Response(400, json=body)).send(request())
    replayed = parse_chat_response(live.raw)
    assert [(c.name, c.arguments) for c in replayed.tool_calls] == [("read_file", {"path": "a"})]


def test_other_bad_requests_still_fail_loudly():
    body = {"error": {"message": "invalid parameter", "code": "invalid_value"}}
    with pytest.raises(ModelCallError) as exc:
        groq_client(lambda r: httpx.Response(400, json=body)).send(request())
    assert exc.value.kind == "http_error"


def test_clients_for_one_model_share_its_provider_limits():
    a = HttpChatClient(get_provider("groq"), "openai/gpt-oss-120b", api_key=FAKE_KEY,
                       transport=httpx.MockTransport(lambda r: httpx.Response(200)))
    b = HttpChatClient(get_provider("groq"), "openai/gpt-oss-120b", api_key=FAKE_KEY,
                       timeout_s=60, transport=httpx.MockTransport(lambda r: httpx.Response(200)))
    assert a.limiter is b.limiter and a.pacer is b.pacer


def test_request_size_refusal_is_labelled_separately_in_the_failure_taxonomy():
    run = RunRow(checker_passed=False, stop_reason="model_error", error_kind="request_too_large",
                 checker_details_json={"subchecks": {}}, permission_denials=0)
    assert failure_type(run) == "request_too_large"
