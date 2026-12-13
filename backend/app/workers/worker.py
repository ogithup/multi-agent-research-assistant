"""ARQ worker entrypoint and lifecycle hooks (S2-MU-1, S2-MU-2, NFR-04, NFR-06).

Started by Docker Compose / CLI via::

    arq app.workers.worker.WorkerSettings
"""

from __future__ import annotations

import os
import uuid
from contextlib import AsyncExitStack
from typing import Any, ClassVar

import structlog
from arq.connections import RedisSettings
from redis.asyncio import Redis

from app import telemetry
from app.core.config import Settings, get_settings
from app.core.logging import configure_logging
from app.db.session import Database
from app.memory import LongTermMemory
from app.orchestrator.checkpointer import open_checkpointer
from app.orchestrator.events import RedisCancelSignal
from app.rag.embeddings import OllamaEmbeddingProvider
from app.services import job_service, upload_service
from app.services.runner import ResearchRunner, load_runner
from app.services.storage import MinioStorage
from app.telemetry.metrics import start_worker_metrics_server
from app.workers.publisher import RedisEventPublisher

logger = structlog.get_logger(__name__)

_DEFAULT_SETTINGS = get_settings()


def _parse_metrics_port() -> int | None:
    raw = os.getenv("WORKER_METRICS_PORT", "").strip()
    if not raw:
        return None
    port = int(raw)
    return port if port > 0 else None


async def startup(ctx: dict[str, Any]) -> None:
    """Initialize shared worker resources (DB pool, Redis cancel/pubsub, checkpointer)."""
    provided = set(ctx)
    settings: Settings = ctx.get("settings") or get_settings()
    ctx["settings"] = settings
    configure_logging(settings)
    telemetry.init_telemetry(release=settings.APP_VERSION)  # no-op without Langfuse keys

    stack = AsyncExitStack()
    ctx["exit_stack"] = stack

    if "db" not in ctx:
        db = Database(settings.DATABASE_URL, echo=settings.DATABASE_ECHO)
        stack.push_async_callback(db.dispose)
        ctx["db"] = db

    if "redis" not in ctx:
        redis_client: Redis = Redis.from_url(settings.REDIS_URL)
        stack.push_async_callback(redis_client.aclose)
        ctx["redis"] = redis_client

    if "cancel_signal" not in ctx and "redis" in ctx:
        ctx["cancel_signal"] = RedisCancelSignal(ctx["redis"])

    if "publisher" not in ctx and "redis" in ctx:
        ctx["publisher"] = RedisEventPublisher(ctx["redis"])

    if "checkpointer" not in ctx and settings.DATABASE_URL.startswith(("postgresql", "postgres")):
        ctx["checkpointer"] = await stack.enter_async_context(
            open_checkpointer(settings.DATABASE_URL)
        )

    if "embeddings" not in ctx:
        ctx["embeddings"] = OllamaEmbeddingProvider(settings.OLLAMA_BASE_URL)

    if "storage" not in ctx:
        ctx["storage"] = MinioStorage.from_settings(settings)

    if "memory" not in ctx and settings.FEATURE_MEMORY and "db" in ctx:
        ctx["memory"] = LongTermMemory(
            ctx["db"],
            ctx["embeddings"],
            top_k=settings.MEMORY_TOP_K,
            max_distance=settings.MEMORY_MAX_DISTANCE,
        )

    if "runner" not in ctx:
        ctx["runner"] = load_runner(
            settings,
            cancel=ctx.get("cancel_signal"),
            checkpointer=ctx.get("checkpointer"),
            memory=ctx.get("memory"),
        )

    metrics_port = _parse_metrics_port()
    if metrics_port is not None and settings.ENV != "test":
        start_worker_metrics_server(metrics_port)
        logger.info("worker_metrics_started", port=metrics_port)

    ctx["owned_keys"] = set(ctx) - provided
    logger.info("worker_started", env=settings.ENV, fake_runner=settings.USE_FAKE_RUNNER)


async def shutdown(ctx: dict[str, Any]) -> None:
    """Cleanly close worker pools on SIGTERM/SIGINT."""
    stack: AsyncExitStack | None = ctx.get("exit_stack")
    if stack is not None:
        await stack.aclose()
    # `arq --watch` restarts with the same ctx: drop what we built (now closed).
    for key in ctx.pop("owned_keys", set()):
        ctx.pop(key, None)
    telemetry.get_tracer().flush()  # send buffered traces before the process exits
    logger.info("worker_stopped")


async def run_research_job(ctx: dict[str, Any], job_id: str) -> str:
    """ARQ task handler executing a single research job by UUID."""
    parsed_id = uuid.UUID(job_id)
    settings: Settings = ctx["settings"]
    db: Database = ctx["db"]
    runner: ResearchRunner = ctx["runner"]
    cancel_signal = ctx.get("cancel_signal")
    publisher = ctx.get("publisher")
    job_try = int(ctx.get("job_try", 1))
    memory: LongTermMemory | None = ctx.get("memory")

    final_status = await job_service.execute_research_job(
        db,
        parsed_id,
        runner,
        timeout_s=settings.JOB_TIMEOUT_SECONDS,
        cancel_signal=cancel_signal,
        allow_resume=job_try > 1,
        publisher=publisher,
        on_report_stored=memory.remember if memory is not None else None,
    )
    return final_status.value if final_status is not None else "missing"


async def index_upload(ctx: dict[str, Any], upload_id: str) -> bool:
    """ARQ task: chunk + embed an uploaded PDF (FR-09). Safe to retry (idempotent)."""
    settings: Settings = ctx["settings"]
    return await upload_service.index_upload(
        ctx["db"],
        ctx["storage"],
        ctx["embeddings"],
        uuid.UUID(upload_id),
        embedding_version=settings.EMBEDDING_VERSION,
    )


class WorkerSettings:
    """Configuration class discovered by ``arq app.workers.worker.WorkerSettings``."""

    functions: ClassVar[list[Any]] = [run_research_job, index_upload]
    on_startup = startup
    on_shutdown = shutdown
    redis_settings = RedisSettings.from_dsn(_DEFAULT_SETTINGS.REDIS_URL)
    max_jobs = 10
    max_tries = 2
    job_timeout = int(_DEFAULT_SETTINGS.JOB_TIMEOUT_SECONDS) + 30
    keep_result = 3600
