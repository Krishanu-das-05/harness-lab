"""Live client behaviour (via MockTransport), TLS, env scrubbing, the child guard, repo hygiene."""

import json
import os
import ssl
from pathlib import Path

import httpx
import pytest

from harnesslab.errors import ModelCallError
from harnesslab.model.http_chat import HttpChatClient
from harnesslab.model.providers import get_provider
from harnesslab.model.scripted import reply
from harnesslab.model.tls import make_ssl_context
from harnesslab.secretscan import scan_diff, scan_text
from harnesslab.tools.exec import run_guarded, run_python
from harnesslab.tools.sandbox import Sandbox
from harnesslab.types import ModelRequest

REPO = Path(__file__).resolve().parents[1]
FAKE_KEY = "FAKE-KEY-FOR-TESTING"


def client_with(handler) -> HttpChatClient:
    return HttpChatClient(get_provider("openrouter"), "x/y:free", api_key=FAKE_KEY,
                          transport=httpx.MockTransport(handler))


def test_tls_context_verifies():
    ctx = make_ssl_context()
    assert ctx.verify_mode == ssl.CERT_REQUIRED and ctx.check_hostname


def test_client_sends_body_and_parses():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["auth"] = request.headers["authorization"]
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, json=reply(calls=[("read_file", {"path": "a"})]))

    resp = client_with(handler).send(ModelRequest("x/y:free", [{"role": "user", "content": "q"}],
                                                  extra={"usage": {"include": True}}))
    assert resp.tool_calls[0].name == "read_file"
    assert seen["auth"] == f"Bearer {FAKE_KEY}"
    assert seen["body"]["usage"] == {"include": True} and seen["body"]["temperature"] == 0


@pytest.mark.parametrize("status,body,kind", [
    (429, {"error": {"message": "Rate limit exceeded: free-models-per-day"}}, "quota_exhausted"),
    (429, {"error": {"message": "Rate limit exceeded, slow down"}}, "rate_limited"),
    (503, {"error": {"message": "upstream unavailable"}}, "http_error"),
    (200, {"error": {"message": "no endpoints found", "code": 404}}, "provider_configuration"),
    (401, {"error": {"message": "invalid test credential"}}, "provider_configuration"),
    (404, {"error": {"message": "model unavailable"}}, "provider_configuration"),
])
def test_client_error_classification(status, body, kind):
    client = client_with(lambda r: httpx.Response(status, json=body))
    with pytest.raises(ModelCallError) as exc:
        client.send(ModelRequest("x/y:free", [{"role": "user", "content": "q"}]))
    assert exc.value.kind == kind
    assert FAKE_KEY not in str(exc.value)


def test_recordings_contain_no_keys(engine):
    """Record through the real HttpChatClient (mock transport) and scan everything stored."""
    from harnesslab.clock import FakeClock
    from harnesslab.config import HarnessConfig
    from harnesslab.harness import execute_run
    from harnesslab.runlog.queries import dump_run
    from harnesslab.taskspec import load_task
    from tests.conftest import scripted_config
    from tests.oracles import ORACLES

    key = "sk-or-v1-" + "f00d" * 16  # assembled at runtime: no literal key in the repo
    seen_auth: list[str] = []
    rate_limited_once: list[bool] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen_auth.append(request.headers["authorization"])
        if not rate_limited_once:
            rate_limited_once.append(True)
            return httpx.Response(429, headers={"retry-after": "1"},
                                  json={"error": {"message": "Rate limit exceeded, slow down"}})
        turn = sum(m["role"] == "assistant" for m in json.loads(request.content)["messages"])
        return httpx.Response(200, json=ORACLES["T02"][turn])

    client = HttpChatClient(get_provider("openrouter"), "x/y:free", api_key=key,
                            transport=httpx.MockTransport(handler))
    config = HarnessConfig(**{**scripted_config().model_dump(), "provider": "openrouter",
                              "model": "x/y:free"})
    result = execute_run(load_task("T02"), config, engine=engine, backend=client,
                         mode="record", clock=FakeClock())
    assert result.passed and seen_auth and all(a == f"Bearer {key}" for a in seen_auth)
    blob = json.dumps(dump_run(engine, result.run_id), default=str)
    assert '"status": "rate_limited"' in blob, "error attempt is part of the recording"
    assert key not in blob
    assert "bearer" not in blob.lower() and "authorization" not in blob.lower()
    assert scan_text(blob) == []


def test_client_refuses_paid_models():
    with pytest.raises(ValueError):
        HttpChatClient(get_provider("openrouter"), "openai/gpt-4o", api_key=FAKE_KEY)


@pytest.fixture
def sandbox(tmp_path):
    fx = tmp_path / "fx"
    fx.mkdir()
    sb = Sandbox.create(fx)
    yield sb
    sb.cleanup()


def _script(sb: Sandbox, body: str) -> str:
    (sb.work / "s.py").write_text(body, encoding="utf-8")
    return run_python(sb, {"path": "s.py"}, 30)


def test_child_env_is_scrubbed(sandbox, monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", FAKE_KEY)
    monkeypatch.setenv("HARNESS_DB_URL", "postgresql://secret-host/db")
    out = _script(sandbox, "import os\nprint(sorted(k for k in os.environ if 'KEY' in k or "
                           "'DB' in k))\nprint(os.environ.get('PYTHONHASHSEED'))")
    assert "[]" in out and "\n0" in out


def test_guard_blocks_outside_reads_writes_and_network(sandbox, tmp_path):
    outside = tmp_path / "outside.txt"
    outside.write_text("secret")
    out = _script(sandbox, f"""
import socket, subprocess
def attempt(label, fn):
    try:
        fn(); print(label, 'ALLOWED')
    except PermissionError as e:
        print(label, 'BLOCKED', e)
attempt('read', lambda: open({str(outside)!r}).read())
attempt('write', lambda: open({str(tmp_path / 'new.txt')!r}, 'w').write('x'))
attempt('net', lambda: socket.create_connection(('127.0.0.1', 9), timeout=1))
attempt('proc', lambda: subprocess.run(['python', '--version']))
attempt('inside', lambda: open('ok.txt', 'w').write('fine'))
""")
    for label in ("read", "write", "net", "proc"):
        assert f"{label} BLOCKED" in out, out
    assert "inside ALLOWED" in out
    assert not (tmp_path / "new.txt").exists()


def test_timeout_kills_child(sandbox):
    (sandbox.work / "spin.py").write_text("while True:\n    pass\n")
    r = run_guarded(sandbox.work, sandbox.tmp, "script", str(sandbox.work / "spin.py"), [], 2)
    assert r.timed_out and r.duration_ms < 15000


SKIP_DIRS = {".git", ".venv", "var", "node_modules", "__pycache__", ".ruff_cache",
             ".pytest_cache"}


def _repo_files():
    for p in REPO.rglob("*"):
        rel = p.relative_to(REPO)
        if p.is_file() and not (SKIP_DIRS & set(rel.parts)) and not rel.name.startswith(".env"):
            yield rel, p


def test_no_secrets_committed():
    hits = [str(rel) for rel, p in _repo_files()
            if scan_text(p.read_text(encoding="utf-8", errors="ignore"))]
    assert not hits, hits


def test_scanner_detects_runtime_assembled_keys():
    fake = "sk-or-v1-" + "0123456789abcdef" * 4
    assert scan_text(f"key={fake}") == ["openrouter_key"]
    assert scan_text("Authorization: Bearer " + "A" * 30) == ["bearer_token"]
    assert scan_text((REPO / "src/harnesslab/secretscan.py").read_text()) == []
    diff = "commit abc123\n+++ b/.env\n+OPENROUTER_API_KEY=" + fake + "\n"
    assert {name for _, name in scan_diff(diff, "t")} == {"env_file_committed",
                                                        "openrouter_key"}


def test_tls_verification_never_disabled():
    banned = ["verify=" + "False", "CERT_" + "NONE", "_create_" + "unverified_context"]
    hits = [str(rel) for rel, p in _repo_files() if p.suffix == ".py"
            and any(b in p.read_text(encoding="utf-8") for b in banned)]
    assert not hits, hits


def test_env_is_gitignored():
    assert ".env" in (REPO / ".gitignore").read_text().splitlines()
    assert os.path.exists(REPO / ".env.example")
