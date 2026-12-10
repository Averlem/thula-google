"""Runtime configuration from environment variables. One place for model ids and locations.

THULA_MODE=local  -> in-memory/JSON store, stubbed AI (no keys, no network). Used by tests and `make local`.
THULA_MODE=cloud  -> Firestore, Vertex AI, BigQuery, Document AI ... (service-account auth, no API keys).
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]


def _env(name: str, default: str) -> str:
    return os.environ.get(name, default)


@dataclass(frozen=True)
class Settings:
    mode: str = field(default_factory=lambda: _env("THULA_MODE", "local"))  # local | cloud
    ai_mode: str = field(default_factory=lambda: _env("THULA_AI_MODE", ""))  # stub | live ("" = follow mode)
    project: str = field(default_factory=lambda: _env("GOOGLE_CLOUD_PROJECT", "thula-averlem"))
    region: str = field(default_factory=lambda: _env("THULA_REGION", "asia-south1"))

    # Model ids are config, never code: check what is actually served on build day (project doc §4.1).
    model_flash: str = field(default_factory=lambda: _env("THULA_MODEL_FLASH", "gemini-3.8-flash"))
    model_lite: str = field(default_factory=lambda: _env("THULA_MODEL_LITE", "gemini-3.5-flash-lite"))
    # Answers when model_flash is out of capacity (thula.ai.Breaker); "" turns the fallback off.
    model_fallback: str = field(default_factory=lambda: _env("THULA_MODEL_FALLBACK", "gemini-3.5-flash"))
    model_embed: str = field(default_factory=lambda: _env("THULA_MODEL_EMBED", "gemini-embedding-2"))
    model_live: str = field(default_factory=lambda: _env("THULA_MODEL_LIVE", "gemini-live-2.5-flash-native-audio"))
    model_tts: str = field(default_factory=lambda: _env("THULA_MODEL_TTS", "gemini-2.5-flash-tts"))
    embed_dim: int = field(default_factory=lambda: int(_env("THULA_EMBED_DIM", "768")))

    gemini_location: str = field(default_factory=lambda: _env("THULA_GEMINI_LOCATION", "global"))
    documentai_location: str = field(default_factory=lambda: _env("THULA_DOCAI_LOCATION", "us"))
    documentai_processor: str = field(default_factory=lambda: _env("THULA_DOCAI_PROCESSOR", ""))
    search_location: str = field(default_factory=lambda: _env("THULA_SEARCH_LOCATION", "global"))
    search_engine: str = field(default_factory=lambda: _env("THULA_SEARCH_ENGINE", "thula-circular-archive"))
    translation_location: str = field(default_factory=lambda: _env("THULA_TRANSLATION_LOCATION", "us-central1"))
    speech_location: str = field(default_factory=lambda: _env("THULA_SPEECH_LOCATION", "asia-southeast1"))
    model_armor_location: str = field(default_factory=lambda: _env("THULA_MODEL_ARMOR_LOCATION", "asia-south1"))
    model_armor_template: str = field(default_factory=lambda: _env("THULA_MODEL_ARMOR_TEMPLATE", "thula-default"))
    guard_url: str = field(default_factory=lambda: _env("THULA_GUARD_URL", ""))
    # Cloud Translation glossary id (Terraform: thula-terms); "" = translate without a glossary
    glossary: str = field(default_factory=lambda: _env("THULA_GLOSSARY", ""))
    # off | monitor | enforce ("" = off in local mode, monitor in cloud mode); see thula.api.deps
    appcheck: str = field(default_factory=lambda: _env("THULA_APPCHECK", ""))
    require_mfa_roles: tuple[str, ...] = field(default_factory=lambda: tuple(
        r.strip() for r in _env("THULA_REQUIRE_MFA_ROLES", "").split(",") if r.strip()))

    bq_dataset: str = field(default_factory=lambda: _env("THULA_BQ_DATASET", "thula"))
    bq_views: str = field(default_factory=lambda: _env("THULA_BQ_VIEWS", "thula_views"))
    circulars_bucket: str = field(default_factory=lambda: _env("THULA_CIRCULARS_BUCKET", ""))
    uploads_bucket: str = field(default_factory=lambda: _env("THULA_UPLOADS_BUCKET", ""))

    district: str = field(default_factory=lambda: _env("THULA_DISTRICT", "Nuwara Eliya"))
    seed: int = field(default_factory=lambda: int(_env("THULA_SEED", "2026")))
    local_data_dir: Path = field(default_factory=lambda: Path(_env("THULA_LOCAL_DATA", str(REPO / "data" / "local"))))

    @property
    def ai_live(self) -> bool:
        if self.ai_mode:
            return self.ai_mode == "live"
        return self.mode == "cloud"


@lru_cache(maxsize=1)
def settings() -> Settings:
    return Settings()
