"""Issue #38: settings names and defaults must match compose / .env.example."""

from __future__ import annotations

import pytest

from app.core.config import Settings


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("APP_ENV", "ENV", "DATABASE_URL"):
        monkeypatch.delenv(name, raising=False)


def test_app_env_is_read_from_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    # compose.yaml and .env.example use APP_ENV=local
    monkeypatch.setenv("APP_ENV", "local")
    assert Settings(_env_file=None).ENV == "local"


@pytest.mark.parametrize("value", ["dev", "test", "staging", "prod"])
def test_app_env_accepts_every_environment(monkeypatch: pytest.MonkeyPatch, value: str) -> None:
    monkeypatch.setenv("APP_ENV", value)
    assert value == Settings(_env_file=None).ENV


def test_prod_is_production(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("APP_ENV", "prod")
    assert Settings(_env_file=None).is_production


def test_env_name_still_works_for_code_and_tests() -> None:
    assert Settings(ENV="test", _env_file=None).ENV == "test"


def test_default_database_port_matches_compose_and_env_example() -> None:
    # Running the API outside compose must connect to the compose postgres (host port 5433).
    assert Settings(_env_file=None).DATABASE_URL.endswith("@localhost:5433/mara")
