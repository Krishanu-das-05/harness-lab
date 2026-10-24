"""Unit tests: sandbox confinement, normalization, hashing, tokens, config ids, parsing."""

from pathlib import Path

import pytest

from harnesslab.config import load_config
from harnesslab.errors import ModelCallError, ReplayDivergence, ReplayExhausted, ToolError
from harnesslab.model.parsing import parse_chat_response
from harnesslab.model.providers import check_model_allowed, get_provider
from harnesslab.model.replayer import RecordedCall, Replayer
from harnesslab.model.scripted import reply
from harnesslab.policies.tokens import estimate_tokens
from harnesslab.tools.normalize import normalize_output, truncate
from harnesslab.tools.sandbox import Sandbox
from harnesslab.types import ModelRequest
from tests.conftest import scripted_config


@pytest.fixture
def sandbox(tmp_path):
    fixture = tmp_path / "fx"
    (fixture / "src").mkdir(parents=True)
    (fixture / "src" / "a.py").write_text("x = 1\n")
    sb = Sandbox.create(fixture)
    yield sb
    sb.cleanup()


@pytest.mark.parametrize("bad", [
    "../x", "src/../../x", "/etc/passwd", "C:\\Windows\\win.ini", "c:/x", "\\\\server\\share",
    "//server/share", "src/a.py:stream", "CON", "src/nul.txt", "src/trailing.", "a\x00b",
])
def test_sandbox_rejects_escapes(sandbox, bad):
    with pytest.raises(ToolError):
        sandbox.resolve(bad)


@pytest.mark.parametrize("good,rel", [
    ("src/a.py", "src/a.py"), ("/work/src/a.py", "src/a.py"), ("./src//a.py", "src/a.py"),
    ("src\\a.py", "src/a.py"), ("/work", ""), ("", ""),
])
def test_sandbox_accepts_relative(sandbox, good, rel):
    assert sandbox.rel(sandbox.resolve(good)) == rel


def test_sandbox_rejects_symlink_escape(sandbox, tmp_path):
    outside = tmp_path / "outside.txt"
    outside.write_text("secret")
    link = sandbox.work / "link.txt"
    try:
        link.symlink_to(outside)
    except OSError:
        pytest.skip("symlinks need extra privileges on this Windows machine")
    with pytest.raises(ToolError):
        sandbox.resolve("link.txt")


def test_normalize_paths_and_timings(sandbox):
    raw = (f"{sandbox.work}\\src\\a.py:3: AssertionError\r\n"
           f"see {str(sandbox.tmp).replace(chr(92), '/')}/x\n"
           "tests\\test_a.py F\n2 failed in 0.13s")
    out = normalize_output(raw, sandbox.work, sandbox.tmp)
    assert out == ("/work/src/a.py:3: AssertionError\nsee /tmp/x\n"
                   "tests/test_a.py F\n2 failed in <t>s")


def test_truncate_is_deterministic():
    text = "x" * 10000
    assert truncate(text) == truncate(text)
    assert "[truncated 4500 chars]" in truncate(text)
    assert truncate("short") == "short"


def test_request_hash_ignores_key_order():
    a = ModelRequest("m", [{"role": "user", "content": "hi"}], seed=1)
    b = ModelRequest("m", [{"content": "hi", "role": "user"}], seed=1)
    assert a.hash() == b.hash()
    assert a.hash() != ModelRequest("m", [{"role": "user", "content": "hi"}], seed=2).hash()


def test_token_estimate_monotonic():
    small = estimate_tokens([{"role": "user", "content": "a" * 35}])
    big = estimate_tokens([{"role": "user", "content": "a" * 3500}])
    assert 0 < small < big and big >= 1000


def test_config_id_stable_and_sensitive():
    a = scripted_config()
    assert a.config_id == scripted_config().config_id
    assert a.config_id != scripted_config(max_steps=5).config_id
    assert a.config_id == a.model_copy(update={"name": "renamed"}).config_id
    assert load_config("configs/baseline.toml").knobs.loop == "react"


def test_free_only_guard():
    with pytest.raises(ValueError):
        check_model_allowed(get_provider("openrouter"), "openai/gpt-4o")
    check_model_allowed(get_provider("openrouter"), "x/y:free")
    check_model_allowed(get_provider("groq"), "openai/gpt-oss-20b")


def test_parse_tool_calls_and_errors():
    resp = parse_chat_response(reply(calls=[("read_file", {"path": "a"}), ("x", "{bad")]))
    assert resp.tool_calls[0].arguments == {"path": "a"}
    assert resp.tool_calls[1].parse_error
    with pytest.raises(ModelCallError) as exc:
        parse_chat_response({"error": {"message": "no endpoints", "code": 404}})
    assert exc.value.http_status == 404
    with pytest.raises(ModelCallError):
        parse_chat_response({"choices": []})


def _recorded(req: ModelRequest, status="ok", response=None) -> RecordedCall:
    return RecordedCall(1, 0, req.hash(), req.body(), status, None, None,
                        response or reply(content="hi"))


def test_replayer_matches_raises_on_divergence_and_exhaustion():
    req = ModelRequest("m", [{"role": "user", "content": "hi"}])
    other = ModelRequest("m", [{"role": "user", "content": "changed"}])
    assert Replayer([_recorded(req)]).send(req).content == "hi"
    replayer = Replayer([_recorded(req)])
    with pytest.raises(ReplayDivergence, match="replay divergence at model call #0") as exc:
        replayer.send(other)
    assert exc.value.detail["first_differing_message"] == 0 and "diff" in exc.value.detail
    assert replayer.remaining == 1, "a diverging request never consumes the recording"
    with pytest.raises(ReplayExhausted):
        Replayer([]).send(req)


def test_replayer_reraises_recorded_errors():
    req = ModelRequest("m", [{"role": "user", "content": "hi"}])
    rec = RecordedCall(1, 0, req.hash(), req.body(), "timeout", None, "ReadTimeout", None)
    with pytest.raises(ModelCallError) as exc:
        Replayer([rec]).send(req)
    assert exc.value.kind == "timeout"


def test_prompts_exist():
    assert (Path("src/harnesslab/prompts/v1/system.txt")).exists()
