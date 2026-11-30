"""Postgres checkpointer (S2-OG-5, NFR-06): graph state survives a worker crash.

The state is saved after every step under ``thread_id = job_id``. Running the same
job id again continues from the last finished step. The worker opens one saver for
its lifetime:

    async with open_checkpointer(settings.DATABASE_URL) as saver:
        await run_research(job, ctx, checkpointer=saver)

The checkpoint tables are created and migrated by LangGraph itself, not by Alembic.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer
from psycopg.rows import dict_row
from psycopg_pool import AsyncConnectionPool

from app.orchestrator import contracts

MAX_CONNECTIONS = 10


def checkpoint_serde() -> JsonPlusSerializer:
    """Serializer that restores only our own contract types (plus LangGraph's safe set)."""
    allowed = [
        (contracts.__name__, name)
        for name, value in vars(contracts).items()
        if isinstance(value, type) and value.__module__ == contracts.__name__
    ]
    return JsonPlusSerializer(allowed_msgpack_modules=allowed)


def to_psycopg_url(database_url: str) -> str:
    """The app uses SQLAlchemy URLs (postgresql+asyncpg://); psycopg wants plain ones."""
    scheme, separator, rest = database_url.partition("://")
    if not separator or scheme.split("+")[0] not in {"postgresql", "postgres"}:
        raise ValueError("the checkpointer needs a PostgreSQL database URL")
    return f"postgresql://{rest}"


@asynccontextmanager
async def open_checkpointer(database_url: str) -> AsyncIterator[AsyncPostgresSaver]:
    """Open a pooled saver and create its tables if needed.

    A pool, so one dropped connection does not break every later job.
    psycopg needs a selector event loop on Windows; Linux (the containers) is fine.
    """
    async with AsyncConnectionPool(
        to_psycopg_url(database_url),
        max_size=MAX_CONNECTIONS,
        kwargs={"autocommit": True, "prepare_threshold": 0, "row_factory": dict_row},
        check=AsyncConnectionPool.check_connection,
        open=False,
    ) as pool:
        saver = AsyncPostgresSaver(pool, serde=checkpoint_serde())  # type: ignore[arg-type]
        await saver.setup()
        yield saver
