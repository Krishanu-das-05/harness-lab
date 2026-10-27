from __future__ import annotations

import httpx
import pytest

from harnesslab.config import HarnessConfig, Knobs, Params
from harnesslab.runlog.db import make_engine


@pytest.fixture(autouse=True)
def _no_network(monkeypatch: pytest.MonkeyPatch) -> None:
    """Tests never touch the network; MockTransport-based tests are unaffected."""

    def blocked(self, request):  # noqa: ANN001
        raise RuntimeError(f"network disabled in tests: {request.url.host}")

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", blocked)


@pytest.fixture
def engine(tmp_path):
    return make_engine(f"sqlite:///{(tmp_path / 'runs.db').as_posix()}")


BASELINE_KNOBS = {"loop": "react", "permissions": "allow_all", "context": "full",
                  "verification": "none", "recovery": "none"}


def scripted_config(knobs: dict[str, str] | None = None, **params) -> HarnessConfig:
    return HarnessConfig(
        name="scripted-baseline",
        provider="scripted",
        model="scripted/oracle",
        knobs=Knobs(**{**BASELINE_KNOBS, **(knobs or {})}),
        params=Params(**params),
    )


@pytest.fixture
def config() -> HarnessConfig:
    return scripted_config()
