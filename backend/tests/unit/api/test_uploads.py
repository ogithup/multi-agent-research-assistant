"""POST /api/v1/uploads (FR-09, S3-MU-2) on SQLite with in-memory storage."""

from __future__ import annotations

from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import select

from app.db.session import Database
from app.models import Source, Upload
from app.schemas.upload import MAX_UPLOAD_BYTES
from app.services.storage import InMemoryStorage
from app.services.upload_service import clean_filename, validate_pdf

PDF = b"%PDF-1.7\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF\n"


class FakeQueue:
    def __init__(self) -> None:
        self.jobs: list[tuple[str, tuple[Any, ...], dict[str, Any]]] = []

    async def enqueue_job(self, function: str, *args: Any, **kwargs: Any) -> None:
        self.jobs.append((function, args, kwargs))


@pytest.fixture
def storage(app: FastAPI) -> InMemoryStorage:
    s = InMemoryStorage()
    app.state.storage = s
    return s


@pytest.fixture
def queue(app: FastAPI) -> FakeQueue:
    q = FakeQueue()
    app.state.arq_pool = q
    return q


async def test_upload_stores_pdf_privately_and_queues_indexing(
    client: httpx.AsyncClient, database: Database, storage: InMemoryStorage, queue: FakeQueue
) -> None:
    r = await client.post(
        "/api/v1/uploads",
        files={"file": ("../../etc/Rapor 2024!.pdf", PDF, "application/pdf")},
    )
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["filename"] == "Rapor 2024_.pdf"  # no path, odd characters replaced
    assert body["size_bytes"] == len(PDF)

    async with database.session() as s:
        upload = (await s.execute(select(Upload))).scalar_one()
        source = await s.get(Source, upload.source_id)
    assert str(upload.id) == body["id"] and str(upload.source_id) == body["source_id"]
    assert source is not None and source.type == "upload" and source.url == f"upload://{upload.id}"
    assert upload.object_key == f"uploads/{upload.user_id}/{upload.id}.pdf"
    assert storage.objects[upload.object_key] == (PDF, "application/pdf")
    assert queue.jobs == [("index_upload", (str(upload.id),), {"_job_id": f"index:{upload.id}"})]


@pytest.mark.parametrize(
    ("name", "content", "ctype", "status", "code"),
    [
        ("x.pdf", b"MZ\x90\x00 not a pdf", "application/pdf", 415, "UNSUPPORTED_MEDIA_TYPE"),
        ("x.png", PDF, "image/png", 415, "UNSUPPORTED_MEDIA_TYPE"),
        ("x.pdf", b"", "application/pdf", 415, "UNSUPPORTED_MEDIA_TYPE"),
        ("x.pdf", b"%PDF-" + b"0" * MAX_UPLOAD_BYTES, "application/pdf", 413, "PAYLOAD_TOO_LARGE"),
    ],
    ids=["exe-renamed", "wrong-mime", "empty", "too-large"],
)
async def test_upload_rejects_non_pdf_and_large_files(
    client: httpx.AsyncClient,
    database: Database,
    storage: InMemoryStorage,
    queue: FakeQueue,
    name: str,
    content: bytes,
    ctype: str,
    status: int,
    code: str,
) -> None:
    r = await client.post("/api/v1/uploads", files={"file": (name, content, ctype)})
    assert r.status_code == status, r.text
    assert r.json()["error"]["code"] == code
    assert storage.objects == {} and queue.jobs == []
    async with database.session() as s:
        assert (await s.execute(select(Upload))).first() is None


def test_octet_stream_pdf_is_accepted_by_magic_bytes() -> None:
    validate_pdf(PDF, "application/octet-stream")
    validate_pdf(b"\xef\xbb\xbf" + PDF, "application/pdf")  # BOM before the header


@pytest.mark.parametrize(
    ("raw", "clean"),
    [
        ("paper.pdf", "paper.pdf"),
        ("C:\\Users\\a\\tez.PDF", "tez.PDF"),
        ("notes", "notes.pdf"),
        ("", "upload.pdf"),
        (None, "upload.pdf"),
        ("..", "upload.pdf"),
    ],
)
def test_clean_filename(raw: str | None, clean: str) -> None:
    assert clean_filename(raw) == clean
