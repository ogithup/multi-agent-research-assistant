"""S4-FU-3: Sentry hata takibi — DSN yoksa no-op, varsa kişisel veri göndermeden açılır."""

from __future__ import annotations

from typing import Any

import pytest
import sentry_sdk

from app.telemetry import errors


@pytest.fixture(autouse=True)
def _fresh(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(errors, "_initialized", False)
    for key in ("SENTRY_DSN", "SENTRY_ENVIRONMENT", "SENTRY_TRACES_SAMPLE_RATE", "APP_RELEASE"):
        monkeypatch.delenv(key, raising=False)


@pytest.fixture
def captured(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    calls: dict[str, Any] = {}
    monkeypatch.setattr(sentry_sdk, "init", lambda **kw: calls.update(kw))
    return calls


def test_no_dsn_is_noop(captured: dict[str, Any]) -> None:
    assert errors.init_error_tracking() is False
    assert captured == {}
    assert errors.error_tracking_enabled() is False


def test_dsn_from_env_inits_without_pii(
    monkeypatch: pytest.MonkeyPatch, captured: dict[str, Any]
) -> None:
    monkeypatch.setenv("SENTRY_DSN", "https://public@o0.ingest.sentry.io/0")
    monkeypatch.setenv("APP_ENV", "prod")
    monkeypatch.setenv("APP_RELEASE", "abc123def456")
    monkeypatch.setenv("SENTRY_TRACES_SAMPLE_RATE", "0.2")

    assert errors.init_error_tracking() is True
    assert captured["dsn"] == "https://public@o0.ingest.sentry.io/0"
    assert captured["environment"] == "prod"
    assert captured["release"] == "abc123def456"
    assert captured["traces_sample_rate"] == pytest.approx(0.2)
    assert captured["max_request_body_size"] == "never"
    privacy = captured.get("data_collection") or {}
    assert privacy.get("user_info") is False or captured.get("send_default_pii") is False
    assert captured["before_send"] is errors._scrub
    assert errors.error_tracking_enabled() is True


def test_second_call_is_noop(monkeypatch: pytest.MonkeyPatch, captured: dict[str, Any]) -> None:
    assert errors.init_error_tracking(dsn="https://k@o0.ingest.sentry.io/1") is True
    captured.clear()
    assert errors.init_error_tracking(dsn="https://k@o0.ingest.sentry.io/1") is True
    assert captured == {}


@pytest.mark.parametrize("raw", ["abc", "-1", "7"])
def test_bad_sample_rate_is_clamped(
    monkeypatch: pytest.MonkeyPatch, captured: dict[str, Any], raw: str
) -> None:
    monkeypatch.setenv("SENTRY_TRACES_SAMPLE_RATE", raw)
    errors.init_error_tracking(dsn="https://k@o0.ingest.sentry.io/1")
    assert 0.0 <= captured["traces_sample_rate"] <= 1.0


def test_init_failure_never_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(**_: Any) -> None:
        raise RuntimeError("bad dsn")

    monkeypatch.setattr(sentry_sdk, "init", boom)
    assert errors.init_error_tracking(dsn="https://k@o0.ingest.sentry.io/1") is False
    assert errors.error_tracking_enabled() is False


@pytest.mark.parametrize(
    ("version", "expected"),
    [("2.19.0", "send_default_pii"), ("3.0.1", "data_collection")],
)
def test_privacy_options_follow_sdk_major(version: str, expected: str) -> None:
    opts = errors._privacy_options(version)
    assert expected in opts
    if expected == "send_default_pii":
        assert opts["send_default_pii"] is False
    else:
        assert opts["data_collection"]["user_info"] is False
        assert opts["data_collection"]["http_bodies"] == []
        assert opts["data_collection"]["stack_frame_variables"] is False


def test_scrub_removes_credentials_and_bodies() -> None:
    event: dict[str, Any] = {
        "request": {
            "headers": {"Authorization": "Bearer secret", "Cookie": "a=b", "Accept": "*/*"},
            "data": {"question": "kullanıcının sorusu"},
            "cookies": {"a": "b"},
        }
    }
    out = errors._scrub(event, {})
    assert out is not None
    req = out["request"]
    assert req["headers"]["Authorization"] == "[Filtered]"
    assert req["headers"]["Cookie"] == "[Filtered]"
    assert req["headers"]["Accept"] == "*/*"
    assert "data" not in req
    assert "cookies" not in req
