from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from decimal import Decimal
from unittest.mock import AsyncMock, Mock
from uuid import UUID

import pytest
from sqlalchemy.dialects.postgresql.base import PGDialect
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import Database
from app.rag.retriever import HybridRetriever, RetrievedChunk

_OWNER = "3ac731bd-7e22-4d7a-89ae-fb1c0f84a33d"
_JOB = "51a53526-3a25-4de6-98d9-694d4e5fcad0"
_SOURCE = "6ae6e03a-8ad5-4e43-ade0-ec7ab7c9d8d3"
_CHUNK = "6475c261-0d11-4102-b459-b0a5d65acbd7"
_URL = "https://paper.example/article.pdf"


def _retriever() -> tuple[HybridRetriever, AsyncMock, AsyncMock]:
    rows = Mock()
    rows.mappings.return_value = [
        {
            "id": UUID(_CHUNK),
            "source_id": UUID(_SOURCE),
            "source_url": _URL,
            "text": "Measured LFW accuracy is 99.73%.",
            "page": 3,
            "score": Decimal("0.031"),
        }
    ]
    execute = AsyncMock(return_value=rows)

    @asynccontextmanager
    async def session() -> AsyncIterator[AsyncSession]:
        yield Mock(execute=execute)

    embed = AsyncMock(return_value=[[0.25, 0.75]])
    return (
        HybridRetriever(
            Mock(spec=Database, session=session),
            Mock(dimensions=2, embed=embed),
            user_id=_OWNER,
        ),
        execute,
        embed,
    )


async def test_search_sources_binds_owner_and_candidates_before_ranking() -> None:
    retriever, execute, embed = _retriever()

    hits = await retriever.search_sources(
        " LFW accuracy ", job_id=_JOB, source_urls=[_URL, _URL], k=2
    )

    embed.assert_awaited_once_with(["LFW accuracy"])
    assert hits == [
        RetrievedChunk(_CHUNK, _SOURCE, _URL, "Measured LFW accuracy is 99.73%.", 3, 0.031)
    ]
    assert execute.await_count == 1
    assert execute.await_args is not None
    statement, bindings = execute.await_args.args
    dialect = PGDialect(paramstyle="pyformat")  # type: ignore[no-untyped-call]
    compiled = str(statement.params(**bindings).compile(dialect=dialect))
    assert "j.user_id = %(user_id)s" in compiled and "j.deleted_at IS NULL" in compiled
    assert "s.type IN ('web', 'arxiv', 'semantic_scholar')" in compiled
    assert compiled.count("JOIN accessible_sources AS s ON s.id = c.source_id") == 3
    assert "s.url = ANY(CAST(%(source_urls)s AS text[]))" in compiled
    assert "c.embedding <=>" in compiled and "websearch_to_tsquery" in compiled
    assert "GROUP BY id" in compiled
    assert bindings == {
        "job_id": UUID(_JOB),
        "user_id": UUID(_OWNER),
        "use_source_urls": True,
        "source_urls": [_URL],
        "query": "LFW accuracy",
        "embedding": "[0.25, 0.75]",
        "candidate_limit": 8,
        "rank_offset": 60,
        "limit": 2,
    }


async def test_saved_report_scope_with_lexical_fallback() -> None:
    retriever, execute, embed = _retriever()
    embed.side_effect = TimeoutError("provider unavailable")

    hits = await retriever.search("model size", job_id=_JOB)

    assert len(hits) == 1
    assert execute.await_args is not None
    statement, bindings = execute.await_args.args
    assert not bindings["use_source_urls"]
    assert bindings["embedding"] is None
    assert bindings["source_urls"] == []
    assert "rs.report_id = r.id" in str(statement)
    assert "r.job_id = j.id AND rs.source_id = s.id" in str(statement)


async def test_invalid_query_vector_never_reaches_postgres() -> None:
    retriever, execute, embed = _retriever()
    embed.return_value = [[1.0]]

    with pytest.raises(ValueError, match="invalid query vector"):
        await retriever.search("model size", job_id=_JOB)
    execute.assert_not_awaited()
