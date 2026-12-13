"""History endpoints (S2-MU-3: list + soft delete) and /metrics (S2-MU-4)."""

from __future__ import annotations

import asyncio
import uuid
from typing import Any

import httpx
import pytest
from fastapi import FastAPI

from app.db.session import Database
from app.models import Report, ResearchJob, User
from app.services.fake_runner import run_research as fake_run_research

QUESTIONS = [
    "EdgeFace mi GhostFaceNet mi hangisi daha hızlı?",
    "Hafif dil modelleri mobilde nasıl çalışır?",
    "Yüz tanımada kuantizasyon etkisi nedir?",
]


@pytest.fixture
def app(app: FastAPI) -> FastAPI:
    app.state.runner = fake_run_research
    return app


async def _run(client: httpx.AsyncClient, question: str) -> dict[str, Any]:
    created = await client.post("/api/v1/research", json={"question": question})
    job_id = created.json()["job_id"]
    for _ in range(200):
        body: dict[str, Any] = (await client.get(f"/api/v1/research/{job_id}")).json()
        if body["status"] in {"completed", "failed", "cancelled"}:
            assert body["status"] == "completed", body
            return body
        await asyncio.sleep(0.02)
    raise AssertionError("job did not finish")


async def test_empty_history(client: httpx.AsyncClient) -> None:
    body = (await client.get("/api/v1/reports")).json()
    assert body == {"items": [], "total": 0, "page": 1, "page_size": 20}


async def test_history_lists_newest_first_with_pagination(client: httpx.AsyncClient) -> None:
    for q in QUESTIONS:
        await _run(client, q)
        await asyncio.sleep(0.01)

    body = (await client.get("/api/v1/reports")).json()
    assert body["total"] == 3
    assert [i["question"] for i in body["items"]] == QUESTIONS[::-1]
    assert {"id", "job_id", "title", "question", "summary", "created_at"} <= set(body["items"][0])

    page2 = (await client.get("/api/v1/reports", params={"page": 2, "page_size": 2})).json()
    assert page2["total"] == 3 and page2["page"] == 2 and page2["page_size"] == 2
    assert [i["question"] for i in page2["items"]] == [QUESTIONS[0]]


async def test_history_lists_each_runs_depth(client: httpx.AsyncClient) -> None:
    for depth in ("quick", "deep"):
        created = await client.post(
            "/api/v1/research", json={"question": QUESTIONS[0], "depth": depth}
        )
        job_url = f"/api/v1/research/{created.json()['job_id']}"
        for _ in range(200):
            if (await client.get(job_url)).json()["status"] == "completed":
                break
            await asyncio.sleep(0.02)

    items = (await client.get("/api/v1/reports")).json()["items"]
    assert sorted(i["depth"] for i in items) == ["deep", "quick"]


async def test_history_search_matches_question_and_escapes_wildcards(
    client: httpx.AsyncClient,
) -> None:
    for q in QUESTIONS:
        await _run(client, q)

    hits = (await client.get("/api/v1/reports", params={"query": "ghostface"})).json()
    assert [i["question"] for i in hits["items"]] == [QUESTIONS[0]] and hits["total"] == 1
    # "%" is a literal, not "match everything".
    assert (await client.get("/api/v1/reports", params={"query": "%"})).json()["total"] == 0
    assert (await client.get("/api/v1/reports", params={"query": "yok-boyle-bir"})).json()[
        "items"
    ] == []


async def test_delete_hides_report_from_history_and_get(client: httpx.AsyncClient) -> None:
    keep = await _run(client, QUESTIONS[0])
    drop = await _run(client, QUESTIONS[1])

    response = await client.delete(f"/api/v1/reports/{drop['report_id']}")
    assert response.status_code == 204 and response.content == b""

    listing = (await client.get("/api/v1/reports")).json()
    assert [i["id"] for i in listing["items"]] == [keep["report_id"]] and listing["total"] == 1
    assert (await client.get(f"/api/v1/reports/{drop['report_id']}")).status_code == 404
    assert (await client.get(f"/api/v1/reports/{keep['report_id']}")).status_code == 200
    # Second delete: already gone.
    again = await client.delete(f"/api/v1/reports/{drop['report_id']}")
    assert again.status_code == 404 and again.json()["error"]["code"] == "NOT_FOUND"


async def test_delete_is_soft(client: httpx.AsyncClient, database: Database) -> None:
    job = await _run(client, QUESTIONS[0])
    await client.delete(f"/api/v1/reports/{job['report_id']}")
    async with database.session() as session:
        row = await session.get(ResearchJob, uuid.UUID(job["job_id"]))
        assert row is not None and row.deleted_at is not None
        assert await session.get(Report, uuid.UUID(job["report_id"])) is not None


async def test_other_users_reports_are_invisible_and_undeletable(
    client: httpx.AsyncClient, database: Database
) -> None:
    mine = await _run(client, QUESTIONS[0])
    async with database.session() as session:
        other = User(email="someone-else@example.com")
        session.add(other)
        await session.flush()
        foreign_job = ResearchJob(
            user_id=other.id, question="başkasının sorusu", status="completed"
        )
        session.add(foreign_job)
        await session.flush()
        foreign = Report(job_id=foreign_job.id, title="Başkası", markdown="# x", summary=None)
        session.add(foreign)
        await session.commit()
        foreign_id = str(foreign.id)

    listing = (await client.get("/api/v1/reports")).json()
    assert [i["id"] for i in listing["items"]] == [mine["report_id"]]
    assert (await client.delete(f"/api/v1/reports/{foreign_id}")).status_code == 404


@pytest.mark.parametrize("params", [{"page": 0}, {"page_size": 0}, {"page_size": 101}])
async def test_list_validates_paging(client: httpx.AsyncClient, params: dict[str, int]) -> None:
    assert (await client.get("/api/v1/reports", params=params)).status_code == 422


async def test_metrics_exposes_prometheus_text(client: httpx.AsyncClient) -> None:
    response = await client.get("/api/v1/metrics")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/plain")
    assert "mara_" in response.text or "python_gc" in response.text
