"""API settings from environment variables (never from request data)."""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Literal


def _int(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, default))
    except ValueError:
        return default


@dataclass(frozen=True)
class Settings:
    mode: Literal["local", "public"] = "local"
    cors_origins: tuple[str, ...] = ("http://localhost:5173", "http://127.0.0.1:5173")
    # Header carrying the real client IP behind a trusted proxy (e.g. "fly-client-ip").
    client_ip_header: str | None = None
    demo_enabled: bool = True
    demo_provider: str = "groq"
    demo_model: str = "openai/gpt-oss-20b"
    demo_daily_cap: int = 40  # live demo runs per day, all visitors together
    demo_per_client_hourly: int = 3
    demo_max_concurrent: int = 2
    approval_timeout_s: int = 120
    assistant_enabled: bool = True
    assistant_model: str = "openai/gpt-oss-120b"
    assistant_daily_cap: int = 200
    assistant_per_client_hourly: int = 20
    plans_dir: str = "evals"
    configs_dir: str = "configs"

    @property
    def local(self) -> bool:
        return self.mode == "local"


def load_settings() -> Settings:
    mode = os.environ.get("HARNESS_API_MODE", "local")
    origins = os.environ.get("HARNESS_CORS_ORIGINS")
    return Settings(
        mode="public" if mode == "public" else "local",
        cors_origins=tuple(o.strip() for o in origins.split(",") if o.strip())
        if origins else Settings.cors_origins,
        client_ip_header=os.environ.get("HARNESS_CLIENT_IP_HEADER") or None,
        demo_enabled=os.environ.get("HARNESS_DEMO_ENABLED", "1") == "1",
        demo_daily_cap=_int("HARNESS_DEMO_DAILY_CAP", 40),
        assistant_enabled=os.environ.get("HARNESS_ASSISTANT_ENABLED", "1") == "1",
        assistant_daily_cap=_int("HARNESS_ASSISTANT_DAILY_CAP", 200),
    )
