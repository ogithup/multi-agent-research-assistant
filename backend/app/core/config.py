"""Application settings.

All configuration comes from environment variables (or a local ``.env`` file).
New variables must also be added to ``.env.example`` (owned by Furkan).
"""

from __future__ import annotations

from functools import lru_cache
from typing import Annotated, Literal

from pydantic import AliasChoices, Field, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

Environment = Literal["local", "dev", "test", "staging", "prod"]
LogLevel = Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
        populate_by_name=True,
    )

    # --- general ---------------------------------------------------------
    APP_NAME: str = "MARA API"
    APP_VERSION: str = "0.1.0"
    # Compose and .env.example set APP_ENV; ENV is kept as an alias.
    ENV: Environment = Field(default="dev", validation_alias=AliasChoices("APP_ENV", "ENV"))
    DEBUG: bool = False
    API_V1_PREFIX: str = "/api/v1"

    # --- logging ---------------------------------------------------------
    LOG_LEVEL: LogLevel = "INFO"
    LOG_JSON: bool = True

    # --- HTTP ------------------------------------------------------------
    # Comma separated in env: CORS_ORIGINS=http://localhost:3000,https://mara.example
    CORS_ORIGINS: Annotated[list[str], NoDecode] = Field(
        default_factory=lambda: ["http://localhost:3000"]
    )

    # --- infrastructure ---------------------------------------------------
    # 5433 = host port of the compose postgres (5432 clashes with a local Postgres).
    DATABASE_URL: str = "postgresql+asyncpg://mara:mara@localhost:5433/mara"
    DATABASE_ECHO: bool = False
    REDIS_URL: str = "redis://localhost:6379/0"

    # --- research jobs (Sprint 1: in-process BackgroundTasks) --------------
    # Fixed developer account used until auth ships (S4-MU-1).
    DEV_USER_EMAIL: str = "dev@mara.local"
    # true: deterministic fake pipeline, no LLM/search API keys needed (UI work, demos).
    USE_FAKE_RUNNER: bool = False
    JOB_TIMEOUT_SECONDS: float = Field(default=600, gt=0)

    @field_validator("CORS_ORIGINS", mode="before")
    @classmethod
    def _split_origins(cls, value: object) -> object:
        if isinstance(value, str):
            return [item.strip() for item in value.split(",") if item.strip()]
        return value

    @property
    def is_production(self) -> bool:
        return self.ENV == "prod"


@lru_cache
def get_settings() -> Settings:
    """Return the cached settings instance (use as a FastAPI dependency)."""
    return Settings()
