from redis.exceptions import ConnectionError

from app.tools.base import ToolRegistry
from app.tools.cache import CachedToolRegistry, ToolCache
from app.tools.pdf import PdfPage, PdfResult
from app.tools.web_search import SearchResult


class _Redis:
    def __init__(self) -> None:
        self.values: dict[str, bytes] = {}
        self.ttls: list[int] = []
        self.broken = False

    async def get(self, key: str, /) -> bytes | None:
        if self.broken:
            raise ConnectionError("redis is unavailable")
        return self.values.get(key)

    async def set(self, key: str, value: bytes, /, *, ex: int) -> bool:
        if self.broken:
            raise ConnectionError("redis is unavailable")
        self.values[key] = value
        self.ttls.append(ex)
        return True


class _Pdf:
    def __init__(self) -> None:
        self.calls = 0

    async def run(self, *, url: str) -> PdfResult:
        self.calls += 1
        return PdfResult(url, (PdfPage(3, "Verbatim PDF text."),))


def _registry(pdf: _Pdf) -> ToolRegistry:
    registry = ToolRegistry()
    registry.register("pdf")(lambda: pdf)
    return registry


async def test_cache_uses_one_day_ttl_and_separates_tenants_users_and_arguments() -> None:
    pdf = _Pdf()
    redis = _Redis()
    registry = _registry(pdf)
    cache = ToolCache(redis)
    first = CachedToolRegistry(registry, cache, tenant_id="org1", user_id="user1")
    alternate_tenant = CachedToolRegistry(registry, cache, tenant_id="org2", user_id="user1")
    alternate_user = CachedToolRegistry(registry, cache, tenant_id="org1", user_id="user2")
    url = "https://paper.example/first.pdf"

    expected = await first.get("pdf").run(url=url)
    assert await first.get("pdf").run(url=url) == expected
    assert pdf.calls == 1
    assert redis.ttls == [86_400]
    assert all(url not in key and "user1" not in key for key in redis.values)

    assert await alternate_tenant.get("pdf").run(url=url) == expected
    assert await alternate_user.get("pdf").run(url=url) == expected
    await first.get("pdf").run(url="https://paper.example/second.pdf")
    assert pdf.calls == 4
    assert len(redis.values) == 4


async def test_cache_reads_through_corrupt_entries_and_redis_unavailability() -> None:
    pdf = _Pdf()
    redis = _Redis()
    registry = CachedToolRegistry(_registry(pdf), ToolCache(redis), user_id="user1")
    url = "https://paper.example/paper.pdf"

    expected = await registry.get("pdf").run(url=url)
    key = next(iter(redis.values))
    redis.values[key] = b"not valid JSON"
    assert await registry.get("pdf").run(url=url) == expected
    assert pdf.calls == 2
    assert redis.values[key] != b"not valid JSON"

    redis.broken = True
    assert await registry.get("pdf").run(url=url) == expected
    assert pdf.calls == 3


async def test_cache_round_trips_search_results_and_distinct_limits() -> None:
    class Search:
        calls = 0

        async def run(self, *, query: str, max_results: int) -> list[SearchResult]:
            self.calls += 1
            return [SearchResult("https://paper.example", query, "Evidence", 0.9)] * max_results

    search = Search()
    registry = ToolRegistry()
    registry.register("web_search")(lambda: search)
    tool = CachedToolRegistry(registry, ToolCache(_Redis()), user_id="user1").get("web_search")
    result = await tool.run(max_results=1, query="EdgeFace")
    assert await tool.run(query="EdgeFace", max_results=1) == result
    assert search.calls == 1
    await tool.run(query="EdgeFace", max_results=2)
    assert search.calls == 2
