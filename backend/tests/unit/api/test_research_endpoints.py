from __future__ import annotations

import asyncio
import uuid
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import select

from app.agents.base import EmitFn
from app.db.session import Database
from app.llm import FakeLLM
from app.models import JobEvent
from app.services.fake_runner import FAKE_SOURCES
from app.services.fake_runner import run_research as fake_run_research
from app.services.runner import ResearchJobInput, RunnerResult, graph_runner
from app.tools.base import ToolError

QUESTION = (
    "Mobil cihazlar için EdgeFace ve GhostFaceNet'i doğruluk, model boyutu ve gecikme "
    "açısından karşılaştır; kaynak göster."
)


@pytest.fixture
def app(app: FastAPI) -> FastAPI:
    app.state.runner = fake_run_research
    return app


async def _wait_for_terminal(client: httpx.AsyncClient, job_id: str) -> dict[str, Any]:
    for _ in range(200):
        response = await client.get(f"/api/v1/research/{job_id}")
        assert response.status_code == 200
        body: dict[str, Any] = response.json()
        if body["status"] in {"completed", "failed", "cancelled"}:
            return body
        await asyncio.sleep(0.02)
    raise AssertionError("job did not finish")


async def _event_types(database: Database, job_id: str) -> list[str]:
    async with database.session() as session:
        rows = await session.scalars(
            select(JobEvent.type).where(JobEvent.job_id == uuid.UUID(job_id)).order_by(JobEvent.id)
        )
        return list(rows)


async def test_create_returns_202_with_links(client: httpx.AsyncClient) -> None:
    response = await client.post("/api/v1/research", json={"question": QUESTION})
    assert response.status_code == 202
    body = response.json()
    job_id = body["job_id"]
    uuid.UUID(job_id)
    assert body["status"] == "queued"
    assert body["status_url"] == f"/api/v1/research/{job_id}"
    assert body["events_url"] == f"/api/v1/research/{job_id}/events"


async def test_fake_runner_flow_produces_report_with_sources(
    client: httpx.AsyncClient, database: Database
) -> None:
    created = await client.post(
        "/api/v1/research", json={"question": QUESTION, "depth": "quick", "lang": "en"}
    )
    job = await _wait_for_terminal(client, created.json()["job_id"])

    assert job["status"] == "completed", job
    assert job["params"]["depth"] == "quick"
    assert job["params"]["source_types"] == ["web", "arxiv", "semantic_scholar"]
    assert job["started_at"] and job["finished_at"]
    assert job["report_id"]

    report = (await client.get(f"/api/v1/reports/{job['report_id']}")).json()
    assert report["job_id"] == job["job_id"]
    assert report["question"] == QUESTION
    assert "[1]" in report["markdown"]
    assert [s["n"] for s in report["sources"]] == [s.n for s in FAKE_SOURCES]
    assert report["sources"][0]["url"] == FAKE_SOURCES[0].url
    assert len(report["sources"]) >= 5  # Demo 1: 5+ kaynak

    events = await _event_types(database, job["job_id"])
    assert events[0] == "agent_started"
    assert events.count("source_found") == len(FAKE_SOURCES)
    assert events[-1] == "completed"


class _FakeTool:
    def __init__(self, fn: Any) -> None:
        self.fn = fn

    async def run(self, **kwargs: Any) -> Any:
        return self.fn(**kwargs)


class _Tools:
    def __init__(self, **tools: Any) -> None:
        self.tools = tools

    def get(self, name: str) -> Any:
        return self.tools[name]


def _search(query: str, max_results: int) -> list[dict[str, str]]:
    return [
        {"url": "https://arxiv.org/abs/2307.01838", "title": "EdgeFace", "snippet": "edge"},
        {"url": "https://example.org/ghost", "title": "GhostFaceNets", "snippet": "ghost"},
        {"url": "https://example.org/paywall", "title": "Paywalled", "snippet": ""},
    ]


def _pdf(url: str) -> dict[str, str]:
    raise ToolError("no PDF")  # the Reader then falls back to the abstract page


def _fetch(url: str) -> dict[str, str]:
    if "paywall" in url:
        raise ToolError("403 paywall")  # what the real fetch tool raises
    return {"text": f"content of {url}"}


async def test_real_graph_end_to_end(
    app: FastAPI,
    client: httpx.AsyncClient,
    database: Database,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """API → Oğuz's graph (FakeLLM + fake tools) → stored report and events."""
    monkeypatch.setattr("app.orchestrator.graph.has_agent", lambda name: False)  # fallback writer
    app.state.runner = graph_runner(
        llm_factory=lambda job: FakeLLM({"writer": "## Bulgular\nEdgeFace [1], GhostFaceNets [2]"}),
        tools=_Tools(web_search=_FakeTool(_search), fetch=_FakeTool(_fetch), pdf=_FakeTool(_pdf)),
    )

    created = await client.post("/api/v1/research", json={"question": QUESTION})
    job = await _wait_for_terminal(client, created.json()["job_id"])
    assert job["status"] == "completed", job

    report = (await client.get(f"/api/v1/reports/{job['report_id']}")).json()
    assert "## Kaynakça" in report["markdown"]
    assert [(s["n"], s["title"]) for s in report["sources"]] == [
        (1, "EdgeFace"),
        (2, "GhostFaceNets"),
    ]

    events = await _event_types(database, job["job_id"])
    assert events.count("source_found") == 2
    assert {"agent_started", "agent_finished"} <= set(events)
    assert events[-1] == "completed"
    assert events.count("completed") == 1  # graph's own terminal event is not duplicated


async def test_runner_failure_marks_job_failed(
    app: FastAPI, client: httpx.AsyncClient, database: Database
) -> None:
    async def broken(job: ResearchJobInput, emit: EmitFn) -> RunnerResult:
        raise RuntimeError("search API down")

    app.state.runner = broken
    created = await client.post("/api/v1/research", json={"question": QUESTION})
    job = await _wait_for_terminal(client, created.json()["job_id"])
    assert job["status"] == "failed"
    assert job["error"]["code"] == "RUNNER_ERROR"
    assert "search API down" in job["error"]["message"]
    assert job["report_id"] is None
    assert (await _event_types(database, job["job_id"]))[-1] == "failed"


async def test_runner_timeout_marks_job_failed(app: FastAPI, client: httpx.AsyncClient) -> None:
    async def slow(job: ResearchJobInput, emit: EmitFn) -> RunnerResult:
        await asyncio.sleep(5)
        raise AssertionError("unreachable")

    app.state.runner = slow
    app.state.settings.JOB_TIMEOUT_SECONDS = 0.05
    created = await client.post("/api/v1/research", json={"question": QUESTION})
    job = await _wait_for_terminal(client, created.json()["job_id"])
    assert job["status"] == "failed"
    assert job["error"]["code"] == "TIMEOUT"


@pytest.mark.parametrize(
    "payload",
    [
        {},
        {"question": "kısa"},
        {"question": "   " + "a" * 5 + "   "},
        {"question": "x" * 2001},
        {"question": QUESTION, "depth": "ultra"},
        {"question": QUESTION, "max_budget_usd": 0},
        {"question": QUESTION, "source_types": []},
        {"question": QUESTION, "unknown": True},
    ],
)
async def test_create_validation(client: httpx.AsyncClient, payload: dict[str, Any]) -> None:
    response = await client.post("/api/v1/research", json=payload)
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"


async def test_unknown_job_and_report_return_404(client: httpx.AsyncClient) -> None:
    missing = uuid.uuid4()
    job = await client.get(f"/api/v1/research/{missing}")
    report = await client.get(f"/api/v1/reports/{missing}")
    assert job.status_code == report.status_code == 404
    assert job.json()["error"]["code"] == "NOT_FOUND"


async def test_invalid_uuid_is_422(client: httpx.AsyncClient) -> None:
    response = await client.get("/api/v1/research/not-a-uuid")
    assert response.status_code == 422


async def test_later_sprint_endpoints_return_501(client: httpx.AsyncClient) -> None:
    # Plan approval shipped in S3-MU-3; export is still a stub until S4-MU-2.
    response = await client.get(f"/api/v1/reports/{uuid.uuid4()}/export")
    assert response.status_code == 501
    assert response.json()["error"]["code"] == "NOT_IMPLEMENTED"
