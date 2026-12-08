"""Application settings loaded from environment variables."""

from __future__ import annotations

import os
from functools import lru_cache
from typing import Literal
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

_PG_SCHEMES = (
    "postgres://",
    "postgresql://",
    "postgresql+asyncpg://",
    "postgresql+psycopg2://",
)


def _normalize_pg_url(url: str) -> str:
    """Return a plain ``postgresql://`` URL, rejecting anything non-PostgreSQL."""
    trimmed = url.strip()
    if trimmed.lower().startswith("sqlite"):
        raise ValueError("SQLite is not allowed; PostgreSQL is required.")
    for prefix in _PG_SCHEMES:
        if trimmed.startswith(prefix):
            return "postgresql://" + trimmed[len(prefix) :]
    raise ValueError("DATABASE_URL must be a PostgreSQL connection URL.")


def _normalize_async_pg_url(url: str) -> str:
    """Normalize a PostgreSQL URL to asyncpg and translate libpq SSL params.

    Providers such as Neon emit ``?sslmode=require&channel_binding=require``.
    asyncpg accepts ``ssl=<mode>`` but not ``sslmode``/``channel_binding``, so
    those are translated here.
    """
    parts = urlsplit(_normalize_pg_url(url))
    ssl_value: str | None = None
    kept: list[tuple[str, str]] = []
    for key, value in parse_qsl(parts.query, keep_blank_values=True):
        lowered = key.lower()
        if lowered == "channel_binding":
            continue
        if lowered in ("sslmode", "ssl"):
            ssl_value = value
            continue
        kept.append((key, value))
    if ssl_value:
        kept.append(("ssl", ssl_value))
    return urlunsplit(
        ("postgresql+asyncpg", parts.netloc, parts.path, urlencode(kept), parts.fragment)
    )


def _to_sync_pg_url(url: str) -> str:
    """Convert an async or plain PostgreSQL URL to psycopg2 for sync tools like Alembic.

    psycopg2 uses libpq parameters, so any asyncpg ``ssl`` param is translated
    back to ``sslmode`` and libpq-only params are preserved.
    """
    parts = urlsplit(_normalize_pg_url(url))
    ssl_value: str | None = None
    has_sslmode = False
    kept: list[tuple[str, str]] = []
    for key, value in parse_qsl(parts.query, keep_blank_values=True):
        lowered = key.lower()
        if lowered == "sslmode":
            has_sslmode = True
            kept.append((key, value))
            continue
        if lowered == "ssl":
            ssl_value = value
            continue
        kept.append((key, value))
    if ssl_value and not has_sslmode:
        kept.append(("sslmode", ssl_value))
    return urlunsplit(
        ("postgresql+psycopg2", parts.netloc, parts.path, urlencode(kept), parts.fragment)
    )


class Settings(BaseSettings):
    """Application configuration sourced from environment variables and .env."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    app_name: str = Field(default="Procucev Speech-to-Text")
    app_env: Literal["development", "production", "test"] = Field(default="development")
    log_level: str = Field(default="INFO")
    cors_origins: str = Field(default="http://localhost:8000,http://127.0.0.1:8000")

    database_url: str = Field(
        default="postgresql+asyncpg://postgres:postgres@localhost:5432/stt_db"
    )
    sync_database_url: str | None = Field(default=None)

    stt_engine: Literal["whisper", "gemini"] | None = Field(default=None)

    whisper_model: str | None = Field(default=None)
    whisper_compute_type: str = Field(default="int8")
    whisper_device: str = Field(default="cpu")
    whisper_model_cache: str = Field(default="./models_cache")
    whisper_vad_filter: bool = Field(default=True)

    gemini_api_key: str | None = Field(default=None)
    gemini_live_model: str = Field(default="gemini-2.0-flash-live-001")

    ws_max_chunk_bytes: int = Field(default=524_288, ge=1024, le=10_485_760)
    ws_max_session_bytes: int = Field(default=52_428_800, ge=65_536)
    ws_max_messages_per_minute: int = Field(default=120, ge=10)
    ws_max_connections_per_ip: int = Field(default=5, ge=1)
    api_max_text_length: int = Field(default=100_000, ge=100)

    @field_validator("database_url")
    @classmethod
    def validate_postgres_url(cls, value: str) -> str:
        """Ensure DATABASE_URL points to PostgreSQL and uses asyncpg."""
        return _normalize_async_pg_url(value)

    @model_validator(mode="after")
    def apply_environment_defaults(self) -> "Settings":
        """Resolve sync DB URL and deployed environment STT defaults."""
        if self.sync_database_url:
            self.sync_database_url = _to_sync_pg_url(self.sync_database_url)
        else:
            self.sync_database_url = _to_sync_pg_url(self.database_url)

        is_deployed = (
            self.app_env == "production"
            or bool(os.getenv("RENDER"))
            or bool(os.getenv("RAILWAY_ENVIRONMENT"))
        )

        if self.stt_engine is None:
            if is_deployed and self.gemini_api_key:
                self.stt_engine = "gemini"
            else:
                self.stt_engine = "whisper"

        if self.whisper_model is None:
            self.whisper_model = "base" if is_deployed else "small"

        return self

    @property
    def cors_origin_list(self) -> list[str]:
        """Return parsed CORS origins."""
        origins = [item.strip() for item in self.cors_origins.split(",") if item.strip()]
        return origins or ["*"]


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached application settings instance."""
    return Settings()
