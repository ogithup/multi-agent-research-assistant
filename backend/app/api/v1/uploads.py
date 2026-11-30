"""PDF upload (FR-09). Implemented in S3-MU-2."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, File, UploadFile, status

from app.api.deps import ERROR_RESPONSES, NOT_IMPLEMENTED_RESPONSE
from app.core.errors import NotImplementedYetError
from app.schemas.upload import UploadRead

router = APIRouter(prefix="/uploads", tags=["uploads"])


@router.post(
    "",
    response_model=UploadRead,
    status_code=status.HTTP_201_CREATED,
    summary="Upload a PDF (≤ 20 MB) to use as a research source",
    responses={
        413: {"description": "File too large"},
        **ERROR_RESPONSES,
        **NOT_IMPLEMENTED_RESPONSE,
    },
)
async def upload_pdf(file: Annotated[UploadFile, File()]) -> UploadRead:
    raise NotImplementedYetError("Ships in S3-MU-2")
