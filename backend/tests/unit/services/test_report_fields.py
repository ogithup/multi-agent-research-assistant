"""Issue #37: ``inaccessible_sources`` and ``partial`` must be stored and returned (FR-08)."""

from __future__ import annotations

import asyncio
from typing import Any

import httpx
import pytest
from fastapi import FastAPI

from app.agents.base import EmitFn
from app.services.runner import ResearchJobInput, RunnerResult, RunnerSource

PAYWALL = "https://example.org/paywall"


def _runner(result: RunnerResult) -> Any:
    async def run(job: ResearchJobInput, emit: EmitFn) -> RunnerResult:
        return result

    return run


async def _report_for(app: FastAPI, client: httpx.AsyncClient, result: RunnerResult) -> Any:
    app.state.runner = _runner(result)
    created = await client.post(
        "/api/v1/research", json={"question": "EdgeFace mi GhostFaceNet mi?"}
    )
    assert created.status_code == 202
    job_id = created.json()["job_id"]
    for _ in range(200):
        job = (await client.get(f"/api/v1/research/{job_id}")).json()
        if job["status"] in {"completed", "failed", "cancelled"}:
            break
        await asyncio.sleep(0.02)
    assert job["status"] == "completed", job
    response = await client.get(f"/api/v1/reports/{job['report_id']}")
    assert response.status_code == 200
    return response.json()


async def test_report_returns_stored_inaccessible_sources_and_partial(
    app: FastAPI, client: httpx.AsyncClient
) -> None:
    result = RunnerResult(
        markdown="# R [1]",
        sources=[RunnerSource(n=1, url="https://example.org/a", title="A")],
        inaccessible_sources=[PAYWALL, "https://example.org/blocked"],
        partial=True,
    )
    report = await _report_for(app, client, result)
    assert report["inaccessible_sources"] == [PAYWALL, "https://example.org/blocked"]
    assert report["partial"] is True


async def test_report_defaults_when_nothing_is_inaccessible(
    app: FastAPI, client: httpx.AsyncClient
) -> None:
    result = RunnerResult(
        markdown="# R [1]",
        sources=[RunnerSource(n=1, url="https://example.org/b", title="B")],
    )
    report = await _report_for(app, client, result)
    assert report["inaccessible_sources"] == []
    assert report["partial"] is False


@pytest.fixture
def app(app: FastAPI) -> FastAPI:
    return app
