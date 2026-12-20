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
    monkeypatch.setenv("JWT_SECRET", "x" * 40)  # required in staging/prod
    assert value == Settings(_env_file=None).ENV


def test_prod_is_production(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("APP_ENV", "prod")
    monkeypatch.setenv("JWT_SECRET", "x" * 40)
    assert Settings(_env_file=None).is_production


def test_env_name_still_works_for_code_and_tests() -> None:
    assert Settings(ENV="test", _env_file=None).ENV == "test"


def test_default_database_port_matches_compose_and_env_example() -> None:
    # Running the API outside compose must connect to the compose postgres (host port 5433).
    assert Settings(_env_file=None).DATABASE_URL.endswith("@localhost:5433/mara")


@pytest.mark.parametrize("env", ["staging", "prod"])
@pytest.mark.parametrize("secret", [None, "short", "dev-only-insecure-jwt-secret-change-me"])
def test_weak_jwt_secret_rejected_outside_dev(
    monkeypatch: pytest.MonkeyPatch, env: str, secret: str | None
) -> None:
    monkeypatch.setenv("APP_ENV", env)
    if secret is None:
        monkeypatch.delenv("JWT_SECRET", raising=False)
    else:
        monkeypatch.setenv("JWT_SECRET", secret)
    with pytest.raises(ValueError, match="JWT_SECRET"):
        Settings(_env_file=None)


@pytest.mark.parametrize(
    ("env", "explicit", "expected"),
    [
        ("dev", None, False),
        ("test", None, False),
        ("prod", None, True),
        ("staging", None, True),
        ("dev", True, True),
        ("prod", False, False),
    ],
)
def test_auth_required_defaults(env: str, explicit: bool | None, expected: bool) -> None:
    s = Settings(ENV=env, JWT_SECRET="x" * 40, AUTH_REQUIRED=explicit, _env_file=None)
    assert s.auth_required is expected


def test_rate_limit_storage_defaults() -> None:
    assert Settings(ENV="test", _env_file=None).rate_limit_storage == "memory://"
    dev = Settings(ENV="dev", REDIS_URL="redis://r:6379/0", _env_file=None)
    assert dev.rate_limit_storage == "redis://r:6379/0"


def test_blank_env_values_mean_default(monkeypatch: pytest.MonkeyPatch) -> None:
    for key in ("AUTH_REQUIRED", "JWT_SECRET", "RATE_LIMIT_STORAGE_URL"):
        monkeypatch.setenv(key, "")
    s = Settings(ENV="dev", _env_file=None)
    assert s.AUTH_REQUIRED is None and s.auth_required is False
    assert s.JWT_SECRET.startswith("dev-only")
    monkeypatch.setenv("APP_ENV", "prod")
    with pytest.raises(ValueError, match="JWT_SECRET"):
        Settings(_env_file=None)  # a blank secret is never accepted in prod
