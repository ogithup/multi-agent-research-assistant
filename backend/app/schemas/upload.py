from __future__ import annotations

import uuid
from datetime import datetime

from app.schemas.common import APIModel

MAX_UPLOAD_BYTES = 20 * 1024 * 1024  # FR-09


class UploadRead(APIModel):
    id: uuid.UUID
    source_id: uuid.UUID
    filename: str
    size_bytes: int
    created_at: datetime
