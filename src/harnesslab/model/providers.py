"""OpenAI-compatible providers. One client implementation, configured per provider."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class ProviderConfig:
    name: str
    base_url: str
    api_key_env: str
    rpm: int
    free_only: bool = False
    extra_body: dict[str, Any] = field(default_factory=dict)


PROVIDERS: dict[str, ProviderConfig] = {
    "openrouter": ProviderConfig(
        name="openrouter",
        base_url="https://openrouter.ai/api/v1",
        api_key_env="OPENROUTER_API_KEY",
        rpm=15,
        free_only=True,
        extra_body={"usage": {"include": True}},
    ),
    "groq": ProviderConfig(
        name="groq",
        base_url="https://api.groq.com/openai/v1",
        api_key_env="GROQ_API_KEY",
        rpm=25,
    ),
    # Offline fake backends used by tests and development; never touches the network.
    "scripted": ProviderConfig(name="scripted", base_url="", api_key_env="", rpm=0),
}


def get_provider(name: str) -> ProviderConfig:
    try:
        return PROVIDERS[name]
    except KeyError:
        raise ValueError(f"unknown provider: {name}") from None


def check_model_allowed(provider: ProviderConfig, model: str) -> None:
    """Spend guard: a free-only provider must never be called with a paid model id."""
    if provider.free_only and not model.endswith(":free"):
        raise ValueError(
            f"refusing model {model!r} on {provider.name}: only ':free' models are allowed"
        )
