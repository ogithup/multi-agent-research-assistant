"""PDF upload (FR-09, S3-MU-2)."""

from __future__ import annotations

import uuid
from typing import TYPE_CHECKING, Annotated

import structlog
from fastapi import APIRouter, BackgroundTasks, File, Request, UploadFile, status

from app.api.deps import ERROR_RESPONSES, CurrentUser, DbSession, Storage
from app.core.errors import ErrorResponse
from app.rag.embeddings import OllamaEmbeddingProvider
from app.schemas.upload import MAX_UPLOAD_BYTES, UploadRead
from app.services import upload_service

if TYPE_CHECKING:
    from app.db.session import Database
    from app.services.storage import ObjectStorage

logger = structlog.get_logger(__name__)
router = APIRouter(prefix="/uploads", tags=["uploads"])

INDEX_JOB_NAME = "index_upload"


@router.post(
    "",
    response_model=UploadRead,
    status_code=status.HTTP_201_CREATED,
    summary="Upload a PDF (≤ 20 MB) to use as a research source",
    responses={
        413: {"model": ErrorResponse, "description": "File too large"},
        415: {"model": ErrorResponse, "description": "Not a PDF"},
        **ERROR_RESPONSES,
    },
)
async def upload_pdf(
    file: Annotated[UploadFile, File()],
    request: Request,
    background_tasks: BackgroundTasks,
    session: DbSession,
    user: CurrentUser,
    storage: Storage,
) -> UploadRead:
    # Read one byte past the limit: enough to reject without holding a huge body.
    body = await file.read(MAX_UPLOAD_BYTES + 1)
    upload = await upload_service.create_upload(
        session,
        storage,
        user,
        filename=file.filename,
        content_type=file.content_type,
        body=body,
    )
    await session.commit()  # the worker must see the rows before it indexes

    settings = request.app.state.settings
    arq_pool = getattr(request.app.state, "arq_pool", None)
    if arq_pool is not None:
        await arq_pool.enqueue_job(INDEX_JOB_NAME, str(upload.id), _job_id=f"index:{upload.id}")
    else:  # no worker (tests, minimal local run): index in-process after the response
        background_tasks.add_task(
            _index_in_process,
            request.app.state.db,
            storage,
            upload.id,
            settings.OLLAMA_BASE_URL,
            settings.EMBEDDING_VERSION,
        )
    return UploadRead(
        id=upload.id,
        source_id=upload.source_id,
        filename=upload.filename,
        size_bytes=upload.size_bytes,
        created_at=upload.created_at,
    )


async def _index_in_process(
    db: Database, storage: ObjectStorage, upload_id: uuid.UUID, ollama_url: str, version: str
) -> None:
    try:
        await upload_service.index_upload(
            db,
            storage,
            OllamaEmbeddingProvider(ollama_url),
            upload_id,
            embedding_version=version,
        )
    except Exception:
        # The upload itself is stored; indexing can be retried later.
        logger.warning("upload_index_failed", upload_id=str(upload_id), exc_info=True)
