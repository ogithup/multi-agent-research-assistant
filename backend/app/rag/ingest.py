"""Index a user's already-authorized PDF upload."""

from __future__ import annotations

from dataclasses import dataclass
from hashlib import sha256
from math import isfinite
from typing import Protocol
from uuid import UUID

from app.rag.chunker import chunk_text
from app.rag.embeddings import EmbeddingProvider
from app.schemas.upload import MAX_UPLOAD_BYTES
from app.tools.pdf import PdfError, read_pdf

_EMBED_BATCH_SIZE = 32


@dataclass(frozen=True)
class PdfIndexKey:
    user_id: UUID
    upload_id: UUID
    source_id: UUID
    content_hash: str
    embedding_version: str


@dataclass(frozen=True)
class IndexedChunk:
    """A verbatim PDF page slice with half-open character offsets."""

    ordinal: int
    page: int
    text: str
    start: int
    end: int
    token_count: int
    embedding: tuple[float, ...]


@dataclass(frozen=True)
class PdfIndex:
    key: PdfIndexKey
    chunks: tuple[IndexedChunk, ...]


class PdfIndexStore(Protocol):
    """Verify that the upload and source belong to the user in each operation."""

    async def contains(self, key: PdfIndexKey) -> bool:
        """Check whether this exact upload version is already indexed."""
        ...

    async def save_if_absent(self, index: PdfIndex) -> bool:
        """Publish all chunks atomically, returning False if the key already exists."""
        ...


async def ingest_pdf(
    body: bytes,
    *,
    user_id: UUID,
    upload_id: UUID,
    source_id: UUID,
    embedding_version: str,
    provider: EmbeddingProvider,
    store: PdfIndexStore,
) -> bool:
    """Index an immutable upload. Return True when this call publishes its index."""
    if not body or len(body) > MAX_UPLOAD_BYTES:
        raise PdfError("Expected a PDF upload of at most 20 MiB")
    if not embedding_version.strip() or provider.dimensions <= 0:
        raise ValueError("An embedding model version and a positive dimension are required")

    key = PdfIndexKey(user_id, upload_id, source_id, sha256(body).hexdigest(), embedding_version)
    if await store.contains(key):
        return False

    pages = await read_pdf(body)
    chunks = [(page.number, chunk) for page in pages for chunk in chunk_text(page.text)]
    if not chunks:
        raise PdfError("The PDF has no indexable text")

    indexed: list[IndexedChunk] = []
    for offset in range(0, len(chunks), _EMBED_BATCH_SIZE):
        batch = chunks[offset : offset + _EMBED_BATCH_SIZE]
        vectors = await provider.embed([chunk.text for _, chunk in batch])
        if len(vectors) != len(batch) or any(
            len(vector) != provider.dimensions
            or not any(vector)
            or not all(isfinite(value) for value in vector)
            for vector in vectors
        ):
            raise ValueError("The embedding provider returned invalid vectors")
        for ordinal, ((page, chunk), vector) in enumerate(zip(batch, vectors, strict=True), offset):
            indexed.append(
                IndexedChunk(
                    ordinal=ordinal,
                    page=page,
                    text=chunk.text,
                    start=chunk.start,
                    end=chunk.end,
                    token_count=chunk.token_count,
                    embedding=tuple(vector),
                )
            )
    return await store.save_if_absent(PdfIndex(key, tuple(indexed)))
