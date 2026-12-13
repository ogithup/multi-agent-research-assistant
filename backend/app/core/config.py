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

    # --- quota (FR-18) ---------------------------------------------------------
    # Per user per rolling 24 h: job count is users.quota; spend is this many dollars
    # (requested budgets of jobs still running count as already spent).
    DAILY_USER_QUOTA_USD: float = Field(default=5.0, gt=0)
    # Budget of one follow-up question (FR-14); LLM_MAX_BUDGET_USD still caps it.
    ASK_BUDGET_USD: float = Field(default=0.05, gt=0)

    # --- object storage (MinIO locally, S3 in prod) — FR-09 uploads ------------
    S3_ENDPOINT_URL: str = "http://localhost:9000"
    S3_ACCESS_KEY: str = Field(
        default="minio", validation_alias=AliasChoices("S3_ACCESS_KEY", "MINIO_ROOT_USER")
    )
    S3_SECRET_KEY: str = Field(
        default="minio-secret",
        validation_alias=AliasChoices("S3_SECRET_KEY", "MINIO_ROOT_PASSWORD"),
    )
    S3_BUCKET_UPLOADS: str = "uploads"

    # --- embeddings / long-term memory (S3-RU-1, S3-MU-2) ------------------
    # Local BGE-M3 served by Ollama (`ollama pull bge-m3`).
    OLLAMA_BASE_URL: str = "http://127.0.0.1:11434"
    # Stored with every chunk; vectors of different versions never mix.
    EMBEDDING_VERSION: str = "bge-m3"
    # FR-19: give the planner the user's most similar previous reports.
    FEATURE_MEMORY: bool = False
    MEMORY_TOP_K: int = Field(default=3, ge=1, le=10)
    # Cosine distance above this is "not related" (0 = same, 2 = opposite).
    MEMORY_MAX_DISTANCE: float = Field(default=0.5, gt=0, le=2)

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
