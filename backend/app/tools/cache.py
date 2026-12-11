"""Redis-backed cache for successful research tool results."""

from __future__ import annotations

import asyncio
import json
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from hashlib import sha256
from math import isfinite
from typing import Any, Protocol

from pydantic import TypeAdapter, ValidationError
from redis.exceptions import RedisError

from .academic import AcademicResult
from .base import Tool, ToolRegistry
from .fetch import FetchResult
from .pdf import PdfResult
from .web_search import SearchResult

TOOL_CACHE_TTL_SECONDS = 24 * 60 * 60
_MAX_CACHE_BYTES = 2 * 1024 * 1024
_CACHEABLE: dict[str, TypeAdapter[Any]] = {
    "arxiv": TypeAdapter(list[AcademicResult]),
    "semantic_scholar": TypeAdapter(list[AcademicResult]),
    "web_search": TypeAdapter(list[SearchResult]),
    "fetch": TypeAdapter(FetchResult),
    "pdf": TypeAdapter(PdfResult),
}


class CacheRedis(Protocol):
    def get(self, key: str, /) -> Awaitable[bytes | str | None]: ...

    def set(self, key: str, value: bytes, /, *, ex: int) -> Awaitable[object]: ...


def _digest(value: object) -> str:
    data = json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return sha256(data.encode("utf-8")).hexdigest()


class ToolCache:
    def __init__(self, redis: CacheRedis, *, timeout_seconds: float = 0.25) -> None:
        if not isfinite(timeout_seconds) or timeout_seconds <= 0:
            raise ValueError("Cache timeout must be positive and finite")
        self._redis = redis
        self._timeout = timeout_seconds

    async def _read[T](self, key: str, adapter: TypeAdapter[T]) -> T | None:
        try:
            async with asyncio.timeout(self._timeout):
                payload = await self._redis.get(key)
            if payload is not None and len(payload) <= _MAX_CACHE_BYTES:
                return adapter.validate_json(payload, strict=True)
        except (RedisError, OSError, ValidationError, UnicodeError):
            return None
        return None

    async def _write[T](self, key: str, adapter: TypeAdapter[T], result: T) -> None:
        try:
            payload = adapter.dump_json(result, warnings="error")
            if len(payload) <= _MAX_CACHE_BYTES:
                async with asyncio.timeout(self._timeout):
                    await self._redis.set(key, payload, ex=TOOL_CACHE_TTL_SECONDS)
        except (RedisError, OSError, ValueError):
            return

    async def _run[T](
        self,
        key: str,
        adapter: TypeAdapter[T],
        load: Callable[[], Awaitable[T]],
    ) -> T:
        cached = await self._read(key, adapter)
        if cached is not None:
            return cached
        result = await load()
        await self._write(key, adapter, result)
        return result


@dataclass(frozen=True)
class _CachedTool:
    name: str
    scope: str
    cache: ToolCache
    tool: Tool
    adapter: TypeAdapter[Any]

    async def run(self, *args: Any, **kwargs: Any) -> object:
        if args:
            return await self.tool.run(*args, **kwargs)
        try:
            fingerprint = _digest([self.name, kwargs])
        except (TypeError, ValueError):
            return await self.tool.run(**kwargs)
        return await self.cache._run(
            f"mara:tools:v1:{self.scope}:{fingerprint}",
            self.adapter,
            lambda: self.tool.run(**kwargs),
        )


class CachedToolRegistry:
    """Bind the app tool registry to one authenticated user's cache namespace."""

    def __init__(
        self,
        registry: ToolRegistry,
        cache: ToolCache,
        *,
        user_id: str,
        tenant_id: str | None = None,
    ) -> None:
        if not user_id.strip() or (tenant_id is not None and not tenant_id.strip()):
            raise ValueError("The cache requires a user and an optional nonempty tenant")
        self._registry = registry
        self._cache = cache
        self._scope = _digest([tenant_id, user_id])

    def get(self, name: str) -> Tool:
        tool = self._registry.get(name)
        adapter = _CACHEABLE.get(name)
        if adapter is None:
            return tool
        return _CachedTool(name, self._scope, self._cache, tool, adapter)
