"""PDF uploads (FR-09, S3-MU-2): validate, store privately, record ownership, index.

Flow: POST /uploads → ``create_upload`` (MIME + magic bytes + size, object to MinIO,
``sources`` row of type ``upload`` + ``uploads`` row owned by the authenticated user)
→ background ``index_upload`` (Rumeysa's ``app.rag.ingest.ingest_pdf`` with
``PgPdfIndexStore``, which re-checks ownership inside the write transaction).
"""

from __future__ import annotations

import hashlib
import re
import uuid
from typing import TYPE_CHECKING

import structlog
from sqlalchemy import Exists, Select, exists, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import NotFoundError, PayloadTooLargeError, UnsupportedMediaTypeError
from app.db.base import utcnow
from app.models import Chunk, Source, SourceType, Upload, User
from app.rag.ingest import PdfIndex, PdfIndexKey, ingest_pdf
from app.schemas.upload import MAX_UPLOAD_BYTES

if TYPE_CHECKING:
    from app.db.session import Database
    from app.rag.embeddings import EmbeddingProvider
    from app.services.storage import ObjectStorage

logger = structlog.get_logger(__name__)

PDF_MIME = "application/pdf"
# Browsers sometimes send these for PDFs; the magic bytes decide.
_ACCEPTED_MIME = frozenset({PDF_MIME, "application/x-pdf", "application/octet-stream", ""})
_PDF_MAGIC = b"%PDF-"
_UNSAFE_NAME = re.compile(r"[^\w.\- ()]+", re.UNICODE)
MAX_FILENAME = 200


def clean_filename(name: str | None) -> str:
    """Display name only (never a path): no directories, control or odd characters."""
    base = (name or "").replace("\\", "/").rsplit("/", 1)[-1]
    base = _UNSAFE_NAME.sub("_", base).strip(" ._") or "upload"
    if not base.lower().endswith(".pdf"):
        base = f"{base}.pdf"
    return base[-MAX_FILENAME:]


def validate_pdf(body: bytes, content_type: str | None) -> None:
    if len(body) > MAX_UPLOAD_BYTES:
        raise PayloadTooLargeError(
            f"PDF must be at most {MAX_UPLOAD_BYTES // (1024 * 1024)} MB",
            details={"max_bytes": MAX_UPLOAD_BYTES},
        )
    if not body:
        raise UnsupportedMediaTypeError("Empty file")
    ctype = (content_type or "").split(";", 1)[0].strip().lower()
    if ctype not in _ACCEPTED_MIME:
        raise UnsupportedMediaTypeError(
            "Only PDF files are accepted", details={"content_type": ctype}
        )
    # Some generators write a few bytes (BOM, whitespace) before the header.
    if _PDF_MAGIC not in body[:1024]:
        raise UnsupportedMediaTypeError("File content is not a PDF")


def object_key(user_id: uuid.UUID, upload_id: uuid.UUID) -> str:
    return f"uploads/{user_id}/{upload_id}.pdf"


async def create_upload(
    session: AsyncSession,
    storage: ObjectStorage,
    user: User,
    *,
    filename: str | None,
    content_type: str | None,
    body: bytes,
) -> Upload:
    """Store the PDF and its ownership. The object is removed again if the DB write fails."""
    validate_pdf(body, content_type)
    upload_id = uuid.uuid4()
    key = object_key(user.id, upload_id)
    digest = hashlib.sha256(body).hexdigest()
    name = clean_filename(filename)

    await storage.put(key, body, PDF_MIME)
    try:
        source = Source(
            url=f"upload://{upload_id}",  # unique, never fetched; owner check via uploads
            title=name,
            type=SourceType.UPLOAD.value,
            hash=digest,
            fetched_at=utcnow(),
        )
        upload = Upload(
            id=upload_id,
            user_id=user.id,
            source=source,
            filename=name,
            content_type=PDF_MIME,
            size_bytes=len(body),
            sha256=digest,
            object_key=key,
        )
        session.add_all([source, upload])
        await session.flush()
    except Exception:
        await storage.delete(key)
        raise
    logger.info("upload_stored", upload_id=str(upload_id), size_bytes=len(body))
    return upload


class PgPdfIndexStore:
    """``app.rag.ingest.PdfIndexStore`` on Postgres; ownership re-checked on every call."""

    def __init__(self, db: Database) -> None:
        self._db = db

    @staticmethod
    def _owned(key: PdfIndexKey) -> Select[Upload]:
        return select(Upload).where(
            Upload.id == key.upload_id,
            Upload.user_id == key.user_id,
            Upload.source_id == key.source_id,
            Upload.deleted_at.is_(None),
        )

    @staticmethod
    def _indexed(key: PdfIndexKey) -> Exists:
        return exists().where(
            Chunk.source_id == key.source_id,
            Chunk.content_hash == key.content_hash,
            Chunk.embedding_version == key.embedding_version,
        )

    async def contains(self, key: PdfIndexKey) -> bool:
        async with self._db.session() as session:
            if await session.scalar(self._owned(key)) is None:
                raise NotFoundError("Upload not found")
            return bool(await session.scalar(select(self._indexed(key))))

    async def save_if_absent(self, index: PdfIndex) -> bool:
        key = index.key
        async with self._db.session() as session:
            # Row lock: two indexing runs of the same upload cannot both publish.
            if await session.scalar(self._owned(key).with_for_update()) is None:
                raise NotFoundError("Upload not found")
            if await session.scalar(select(self._indexed(key))):
                return False
            session.add_all(
                Chunk(
                    source_id=key.source_id,
                    ordinal=c.ordinal,
                    page=c.page,
                    text=c.text,
                    start_char=c.start,
                    end_char=c.end,
                    token_count=c.token_count,
                    content_hash=key.content_hash,
                    embedding_version=key.embedding_version,
                    embedding=list(c.embedding),
                )
                for c in index.chunks
            )
        return True


async def index_upload(
    db: Database,
    storage: ObjectStorage,
    embeddings: EmbeddingProvider,
    upload_id: uuid.UUID,
    *,
    embedding_version: str,
) -> bool:
    """Chunk + embed an upload. True when this call published the index."""
    async with db.session() as session:
        upload = await session.get(Upload, upload_id)
        if upload is None or upload.deleted_at is not None:
            raise NotFoundError("Upload not found", details={"upload_id": str(upload_id)})
        user_id, source_id, key, digest = (
            upload.user_id,
            upload.source_id,
            upload.object_key,
            upload.sha256,
        )
    body = await storage.get(key)
    if hashlib.sha256(body).hexdigest() != digest:
        raise ValueError("Stored upload does not match its recorded hash")
    published = await ingest_pdf(
        body,
        user_id=user_id,
        upload_id=upload_id,
        source_id=source_id,
        embedding_version=embedding_version,
        provider=embeddings,
        store=PgPdfIndexStore(db),
    )
    logger.info("upload_indexed", upload_id=str(upload_id), published=published)
    return published
