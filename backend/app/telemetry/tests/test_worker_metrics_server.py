from __future__ import annotations

import pytest

from app.telemetry import metrics


def test_worker_metrics_server_starts_once_per_port(monkeypatch: pytest.MonkeyPatch) -> None:
    started: list[int] = []
    monkeypatch.setattr(metrics, "start_http_server", lambda port, registry: started.append(port))
    monkeypatch.setattr(metrics, "_started_ports", set())

    metrics.start_worker_metrics_server(9100)
    metrics.start_worker_metrics_server(9100)  # arq --watch restart in the same process
    metrics.start_worker_metrics_server(9101)

    assert started == [9100, 9101]


def test_failed_start_is_retried(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[int] = []

    def flaky(port: int, registry: object) -> None:
        calls.append(port)
        if len(calls) == 1:
            raise OSError("busy")

    monkeypatch.setattr(metrics, "start_http_server", flaky)
    monkeypatch.setattr(metrics, "_started_ports", set())

    with pytest.raises(OSError):
        metrics.start_worker_metrics_server(9100)
    metrics.start_worker_metrics_server(9100)

    assert calls == [9100, 9100]
