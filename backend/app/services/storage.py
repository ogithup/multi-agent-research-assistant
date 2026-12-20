"""Private object storage (MinIO locally, S3 in prod): uploads (FR-09) and exports (FR-13).

Objects are never served directly: only the API reads them back for indexing.
"""

from __future__ import annotations

import asyncio
import io
from typing import Protocol
from urllib.parse import urlsplit

from app.core.config import Settings


class ObjectStorage(Protocol):
    async def put(self, key: str, data: bytes, content_type: str) -> None: ...

    async def get(self, key: str) -> bytes: ...

    async def delete(self, key: str) -> None: ...


class MinioStorage:
    """``minio`` is a sync client: every call runs in a worker thread."""

    def __init__(self, endpoint_url: str, access_key: str, secret_key: str, bucket: str) -> None:
        from minio import Minio

        parts = urlsplit(endpoint_url)
        self._client = Minio(
            parts.netloc or parts.path,
            access_key=access_key,
            secret_key=secret_key,
            secure=parts.scheme == "https",
        )
        self._bucket = bucket
        self._bucket_ready = False

    @classmethod
    def from_settings(cls, settings: Settings, bucket: str | None = None) -> MinioStorage:
        return cls(
            settings.S3_ENDPOINT_URL,
            settings.S3_ACCESS_KEY,
            settings.S3_SECRET_KEY,
            bucket or settings.S3_BUCKET_UPLOADS,
        )

    async def _ensure_bucket(self) -> None:
        if self._bucket_ready:
            return

        def ensure() -> None:
            if not self._client.bucket_exists(self._bucket):
                self._client.make_bucket(self._bucket)

        await asyncio.to_thread(ensure)
        self._bucket_ready = True

    async def put(self, key: str, data: bytes, content_type: str) -> None:
        await self._ensure_bucket()
        await asyncio.to_thread(
            self._client.put_object,
            self._bucket,
            key,
            io.BytesIO(data),
            len(data),
            content_type=content_type,
        )

    async def get(self, key: str) -> bytes:
        def read() -> bytes:
            resp = self._client.get_object(self._bucket, key)
            try:
                return bytes(resp.read())
            finally:
                resp.close()
                resp.release_conn()

        return await asyncio.to_thread(read)

    async def delete(self, key: str) -> None:
        await asyncio.to_thread(self._client.remove_object, self._bucket, key)


class InMemoryStorage:
    """For tests and local runs without MinIO."""

    def __init__(self) -> None:
        self.objects: dict[str, tuple[bytes, str]] = {}

    async def put(self, key: str, data: bytes, content_type: str) -> None:
        self.objects[key] = (data, content_type)

    async def get(self, key: str) -> bytes:
        try:
            return self.objects[key][0]
        except KeyError:
            raise FileNotFoundError(key) from None

    async def delete(self, key: str) -> None:
        self.objects.pop(key, None)
