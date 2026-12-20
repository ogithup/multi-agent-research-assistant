"""S4-MU-2: GET /reports/{id}/export?format=md|pdf (FR-13)."""

from __future__ import annotations

import asyncio
import uuid
from datetime import UTC, datetime
from typing import Any

import httpx
import pymupdf
import pytest
from fastapi import FastAPI

from app.schemas.report import ReportRead, SourceRead
from app.services import export_service
from app.services.fake_runner import run_research as fake_run_research
from app.services.storage import InMemoryStorage

QUESTION = "EdgeFace ve GhostFaceNet'i doğruluk ve hız açısından karşılaştır"


@pytest.fixture
def storage() -> InMemoryStorage:
    return InMemoryStorage()


@pytest.fixture
def app(app: FastAPI, storage: InMemoryStorage) -> FastAPI:
    app.state.runner = fake_run_research
    app.state.export_storage = storage
    return app


async def _report_id(client: httpx.AsyncClient, headers: dict[str, str] | None = None) -> str:
    created = await client.post("/api/v1/research", json={"question": QUESTION}, headers=headers)
    job_id = created.json()["job_id"]
    for _ in range(200):
        body: dict[str, Any] = (
            await client.get(f"/api/v1/research/{job_id}", headers=headers)
        ).json()
        if body["status"] == "completed":
            return str(body["report_id"])
        assert body["status"] not in {"failed", "cancelled"}, body
        await asyncio.sleep(0.02)
    raise AssertionError("job did not finish")


async def test_markdown_export(client: httpx.AsyncClient, storage: InMemoryStorage) -> None:
    rid = await _report_id(client)
    r = await client.get(f"/api/v1/reports/{rid}/export", params={"format": "md"})
    assert r.status_code == 200
    assert r.headers["content-type"] == "text/markdown; charset=utf-8"
    assert r.headers["content-disposition"].startswith('attachment; filename="mara-')
    assert r.headers["content-disposition"].endswith('.md"')
    assert r.headers["cache-control"] == "private, no-store"
    text = r.text
    assert f"**Soru:** {QUESTION}" in text
    report = (await client.get(f"/api/v1/reports/{rid}")).json()
    assert report["markdown"].strip()[:200] in text
    assert "Kaynakça" in text
    assert len(storage.objects) == 1


async def test_pdf_export_is_a_readable_turkish_pdf(
    client: httpx.AsyncClient, storage: InMemoryStorage
) -> None:
    rid = await _report_id(client)
    r = await client.get(f"/api/v1/reports/{rid}/export", params={"format": "pdf"})
    assert r.status_code == 200
    assert r.headers["content-type"] == "application/pdf"
    assert r.content.startswith(b"%PDF-")
    doc = pymupdf.open(stream=r.content, filetype="pdf")
    text = " ".join(page.get_text() for page in doc)
    assert "GhostFaceNet" in text and "karşılaştır" in text  # Turkish glyphs survive
    assert "1 / " in text  # page numbers
    assert doc.metadata is not None and doc.metadata["title"]
    # The stored copy is served next time (no second render).
    key = next(iter(storage.objects))
    storage.objects[key] = (b"%PDF-cached", "application/pdf")
    again = await client.get(f"/api/v1/reports/{rid}/export", params={"format": "pdf"})
    assert again.content == b"%PDF-cached"


async def test_default_format_is_markdown(client: httpx.AsyncClient) -> None:
    rid = await _report_id(client)
    r = await client.get(f"/api/v1/reports/{rid}/export")
    assert r.headers["content-type"].startswith("text/markdown")


async def test_unknown_format_and_unknown_report(client: httpx.AsyncClient) -> None:
    rid = await _report_id(client)
    assert (await client.get(f"/api/v1/reports/{rid}/export?format=docx")).status_code == 422
    missing = await client.get(f"/api/v1/reports/{uuid.uuid4()}/export?format=pdf")
    assert missing.status_code == 404


async def test_other_users_report_is_not_exported(client: httpx.AsyncClient) -> None:
    rid = await _report_id(client)  # dev user (no token)
    tokens = (
        await client.post(
            "/api/v1/auth/register", json={"email": "eve@example.com", "password": "sifre-123456"}
        )
    ).json()
    r = await client.get(
        f"/api/v1/reports/{rid}/export",
        params={"format": "md"},
        headers={"Authorization": f"Bearer {tokens['access_token']}"},
    )
    assert r.status_code == 404


async def test_deleted_report_is_not_exported(client: httpx.AsyncClient) -> None:
    rid = await _report_id(client)
    assert (await client.delete(f"/api/v1/reports/{rid}")).status_code == 204
    assert (await client.get(f"/api/v1/reports/{rid}/export")).status_code == 404


class BrokenStorage:
    async def put(self, key: str, data: bytes, content_type: str) -> None:
        raise ConnectionError("minio down")

    async def get(self, key: str) -> bytes:
        raise ConnectionError("minio down")

    async def delete(self, key: str) -> None:
        raise ConnectionError("minio down")


async def test_storage_outage_does_not_fail_download(
    app: FastAPI, client: httpx.AsyncClient
) -> None:
    app.state.export_storage = BrokenStorage()
    rid = await _report_id(client)
    r = await client.get(f"/api/v1/reports/{rid}/export?format=pdf")
    assert r.status_code == 200 and r.content.startswith(b"%PDF-")


def _report(**overrides: Any) -> ReportRead:
    base: dict[str, Any] = {
        "id": uuid.uuid4(),
        "question": "Kuantizasyon yüz tanımayı nasıl etkiler?",
        "markdown": "# Başlık\n\nBulgu [1].\n\n| Model | Boyut |\n|---|---|\n| A | 1,7M |\n",
        "sources": [SourceRead(n=1, title="Kaynak", url="https://example.org/a")],
        "created_at": datetime(2026, 12, 20, 9, 30, tzinfo=UTC),
    }
    return ReportRead(**{**base, **overrides})


def test_markdown_appends_missing_sections() -> None:
    md = export_service.to_markdown(
        _report(partial=True, inaccessible_sources=["https://paywall.example/x"])
    )
    assert ">\n> **Tarih:** 20.12.2026 09:30 UTC" in md
    assert "kısmi" in md
    assert "## Kaynakça\n\n[1] Kaynak — https://example.org/a" in md
    assert "## Erişilemeyen kaynaklar\n\n- https://paywall.example/x" in md


def test_markdown_keeps_existing_bibliography() -> None:
    md = export_service.to_markdown(_report(markdown="Gövde [1].\n\n## Kaynakça\n[1] X — u"))
    assert md.count("Kaynakça") == 1


def test_raw_html_in_report_is_not_rendered_into_pdf() -> None:
    data = asyncio.run(
        export_service.render(
            _report(markdown='Metin <script>alert(1)</script> <img src="http://x/y.png">'), "pdf"
        )
    )
    doc = pymupdf.open(stream=data, filetype="pdf")
    text = doc[0].get_text()
    assert "<script>" in text  # shown as text, never interpreted


def test_filename_is_ascii_slug() -> None:
    report = _report(title="Şişli'de Çığ: Ölçüm & Öneriler!")
    assert export_service.filename_for(report, "pdf") == "mara-sisli-de-cig-olcum-oneriler.pdf"
    assert export_service.filename_for(_report(question="???"), "md") == "mara-rapor.md"
