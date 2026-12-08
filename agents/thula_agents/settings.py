"""Agent-side configuration (environment only; the agents image does not ship the API package)."""

from __future__ import annotations

import os
from dataclasses import dataclass, field


def _env(name: str, default: str = "") -> str:
    return os.environ.get(name, default)


@dataclass(frozen=True)
class AgentSettings:
    mode: str = field(default_factory=lambda: _env("THULA_MODE", "local"))  # local | cloud
    api_url: str = field(default_factory=lambda: _env("THULA_API_URL", "http://localhost:8080").rstrip("/"))
    model: str = field(default_factory=lambda: _env("THULA_MODEL_FLASH", "gemini-3.8-flash"))
    project: str = field(default_factory=lambda: _env("GOOGLE_CLOUD_PROJECT", "thula-averlem"))
    model_armor_template: str = field(default_factory=lambda: _env("THULA_MODEL_ARMOR_TEMPLATE", ""))
    model_armor_location: str = field(default_factory=lambda: _env("THULA_MODEL_ARMOR_LOCATION", "asia-south1"))
    timeout_s: float = field(default_factory=lambda: float(_env("THULA_AGENT_HTTP_TIMEOUT", "90")))
    default_rulebook: str = field(default_factory=lambda: _env("THULA_RULEBOOK", "nttp-2007"))


def agent_settings() -> AgentSettings:
    return AgentSettings()
