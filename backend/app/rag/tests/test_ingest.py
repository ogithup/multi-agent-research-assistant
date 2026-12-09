from collections.abc import Sequence
from hashlib import sha256
from uuid import UUID, uuid4

import pymupdf
import pytest

from app.rag.ingest import PdfIndex, PdfIndexKey, ingest_pdf
from app.tools.pdf import PdfError


class _Store:
    def __init__(self) -> None:
        self.indexes: dict[PdfIndexKey, PdfIndex] = {}

    async def contains(self, key: PdfIndexKey) -> bool:
        return key in self.indexes

    async def save_if_absent(self, index: PdfIndex) -> bool:
        if index.key in self.indexes:
            return False
        self.indexes[index.key] = index
        return True


class _Embedder:
    dimensions = 2

    def __init__(self, vector: list[float]) -> None:
        self.vector = vector
        self.calls: list[list[str]] = []

    async def embed(self, texts: Sequence[str]) -> list[list[float]]:
        self.calls.append(list(texts))
        return [self.vector.copy() for _ in texts]


def _pdf_bytes() -> bytes:
    with pymupdf.open() as document:  # type: ignore[no-untyped-call]
        document.new_page().insert_text((60, 80), "Source page one.")
        document.new_page()
        document.new_page().insert_text((60, 80), "Source page three.")
        body: bytes = document.tobytes()
    return body


def _upload_ids() -> dict[str, UUID]:
    return {name: uuid4() for name in ("user_id", "upload_id", "source_id")}


async def test_ingest_keeps_page_and_tenant_provenance_and_skips_retries() -> None:
    body = _pdf_bytes()
    store = _Store()
    provider = _Embedder([0.3, 0.4])
    ids = _upload_ids()

    async def ingest(embedding_version: str) -> bool:
        return await ingest_pdf(
            body, **ids, embedding_version=embedding_version, provider=provider, store=store
        )

    assert await ingest("bge-m3:v1")
    assert not await ingest("bge-m3:v1")
    index = next(iter(store.indexes.values()))
    assert index.key == PdfIndexKey(
        ids["user_id"], ids["upload_id"], ids["source_id"], sha256(body).hexdigest(), "bge-m3:v1"
    )
    assert [(chunk.ordinal, chunk.page, chunk.text) for chunk in index.chunks] == [
        (0, 1, "Source page one."),
        (1, 3, "Source page three."),
    ]
    assert all(
        (chunk.start, chunk.end, chunk.embedding) == (0, len(chunk.text), (0.3, 0.4))
        for chunk in index.chunks
    )
    assert provider.calls == [["Source page one.", "Source page three."]]
    assert await ingest("bge-m3:v2")
    assert len(store.indexes) == 2


async def test_ingest_does_not_publish_invalid_embeddings() -> None:
    store = _Store()
    provider = _Embedder([float("nan"), 0.5])
    with pytest.raises(ValueError, match="invalid vectors"):
        await ingest_pdf(
            _pdf_bytes(),
            **_upload_ids(),
            embedding_version="bge-m3",
            provider=provider,
            store=store,
        )
    assert not store.indexes


async def test_ingest_rejects_non_pdf_before_calling_provider() -> None:
    provider = _Embedder([0.3, 0.4])
    with pytest.raises(PdfError, match="PDF header"):
        await ingest_pdf(
            b"invalid",
            **_upload_ids(),
            embedding_version="bge-m3",
            provider=provider,
            store=_Store(),
        )
    assert not provider.calls
