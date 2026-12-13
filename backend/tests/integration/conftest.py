"""Entegrasyon test altyapısı (S2-FU-1): gerçek Postgres + Redis (testcontainers).

    make test-integration       # Docker açık olmalı
    make seed-cassettes         # kasetleri API anahtarsız, sentetik cevaplarla üret
    make record-cassettes       # kasetleri gerçek LLM ile kaydet (ANTHROPIC_API_KEY)

* Bu klasördeki her test otomatik `integration` işaretlidir; `make test` bunları atlar.
* Docker yoksa testler hata değil SKIP olur (Windows'ta Docker Desktop açık değilse).
* Konteynerler oturum başına bir kez açılır; Alembic migration'ları bir kez uygulanır.
  Her test temiz bir Redis DB'si alır.
* DATABASE_URL / REDIS_URL env'leri konteynerlere ayarlanır: Settings, Alembic ve
  worker kodu ek ayar olmadan bunları kullanır.
* Docker yerine hazır servis kullanmak için (CI service container'ı, lokal kurulum):
      IT_POSTGRES_URL=postgresql://mara:mara@localhost:5432/mara_it
      IT_REDIS_URL=redis://localhost:6379/15
  Postgres kullanıcısı CREATE DATABASE / CREATE EXTENSION yetkisine sahip olmalı.
  Bu DB ve Redis DB'si testlerde SİLİNİR; geliştirme verinizin olduğu DB'yi vermeyin.
"""

from __future__ import annotations

import asyncio
import os
import subprocess
import sys
import warnings
from collections.abc import AsyncIterator, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

from app import telemetry
from app.telemetry.testing import RecordingTracer

HERE = Path(__file__).parent
BACKEND = HERE.parents[1]
PG_IMAGE = os.getenv("IT_POSTGRES_IMAGE", "pgvector/pgvector:pg16")  # compose ile aynı
REDIS_IMAGE = os.getenv("IT_REDIS_IMAGE", "redis:7-alpine")

# psycopg (LangGraph Postgres checkpointer) Windows'ta Proactor döngüsüyle çalışmaz.
if sys.platform == "win32":  # pragma: no cover - CI Linux
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())


def pytest_configure(config: pytest.Config) -> None:
    config.addinivalue_line(
        "markers", "cassette(name): entegrasyon testinin LLM kaseti (cassettes/<name>.json)"
    )


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    for item in items:
        if HERE in item.path.parents:
            item.add_marker(pytest.mark.integration)


def _docker_available() -> str | None:
    try:
        import docker

        docker.from_env().ping()
    except Exception as exc:
        return f"Docker'a erişilemiyor ({type(exc).__name__}). Docker Desktop açık mı?"
    return None


@dataclass(frozen=True)
class PgInfo:
    host: str
    port: int
    user: str
    password: str
    db: str

    def url(self, driver: str = "asyncpg", db: str | None = None) -> str:
        scheme = f"postgresql+{driver}" if driver else "postgresql"
        return f"{scheme}://{self.user}:{self.password}@{self.host}:{self.port}/{db or self.db}"


def _set_env(name: str, value: str) -> str | None:
    old = os.environ.get(name)
    os.environ[name] = value
    return old


def _restore_env(name: str, old: str | None) -> None:
    if old is None:
        os.environ.pop(name, None)
    else:
        os.environ[name] = old


def run_alembic(url: str, *args: str) -> subprocess.CompletedProcess[str]:
    """Alembic'i ayrı süreçte çalıştır (env.py ayarları DATABASE_URL'den okur)."""
    return subprocess.run(  # noqa: S603 - sabit komut
        [sys.executable, "-m", "alembic", *args],
        cwd=BACKEND,
        env={**os.environ, "DATABASE_URL": url},
        capture_output=True,
        text=True,
        timeout=180,
        check=False,
    )


EXTERNAL_PG = os.getenv("IT_POSTGRES_URL", "").strip()
EXTERNAL_REDIS = os.getenv("IT_REDIS_URL", "").strip()


@pytest.fixture(scope="session")
def docker_ok() -> None:
    if EXTERNAL_PG and EXTERNAL_REDIS:
        return
    reason = _docker_available()
    if reason:
        pytest.skip(reason)


def _external_postgres(url: str) -> PgInfo:
    """IT_POSTGRES_URL: eklentileri ve migration testi DB'sini (mara_alembic) hazırla."""
    from urllib.parse import urlsplit

    import psycopg

    u = urlsplit(url.replace("+asyncpg", "").replace("+psycopg", ""))
    info = PgInfo(
        host=u.hostname or "localhost",
        port=u.port or 5432,
        user=u.username or "postgres",
        password=u.password or "",
        db=(u.path or "/mara_it").lstrip("/"),
    )
    with psycopg.connect(info.url(driver=""), autocommit=True) as conn:
        conn.execute("CREATE EXTENSION IF NOT EXISTS vector")
        conn.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm")
        exists = conn.execute("SELECT 1 FROM pg_database WHERE datname = 'mara_alembic'").fetchone()
        if not exists:
            conn.execute("CREATE DATABASE mara_alembic")
    return info


@pytest.fixture(scope="session")
def postgres(docker_ok: None) -> Iterator[PgInfo]:
    """Boş, eklentileri kurulu Postgres + pgvector (infra/postgres/init ile aynı)."""
    if EXTERNAL_PG:
        info = _external_postgres(EXTERNAL_PG)
        old = _set_env("DATABASE_URL", info.url())
        try:
            yield info
        finally:
            _restore_env("DATABASE_URL", old)
        return

    from testcontainers.postgres import PostgresContainer

    with PostgresContainer(
        PG_IMAGE, username="mara", password="mara", dbname="mara_it", driver=None
    ) as pg:
        info = PgInfo(
            host=pg.get_container_host_ip(),
            port=int(pg.get_exposed_port(5432)),
            user="mara",
            password="mara",
            db="mara_it",
        )
        pg.exec(
            [
                "psql",
                "-U",
                "mara",
                "-d",
                "mara_it",
                "-c",
                "CREATE EXTENSION IF NOT EXISTS vector",
                "-c",
                "CREATE EXTENSION IF NOT EXISTS pg_trgm",
                "-c",
                "CREATE DATABASE mara_alembic",  # migration testleri için ayrı DB
            ]
        )
        old = _set_env("DATABASE_URL", info.url())
        try:
            yield info
        finally:
            _restore_env("DATABASE_URL", old)


@pytest.fixture(scope="session")
def migrated_postgres(postgres: PgInfo) -> PgInfo:
    """Muhammed'in Alembic migration'ları uygulanmış ana test DB'si."""
    proc = run_alembic(postgres.url(), "upgrade", "head")
    if proc.returncode != 0:
        pytest.fail(f"alembic upgrade head başarısız:\n{proc.stderr[-3000:]}")
    return postgres


@pytest.fixture(scope="session")
def redis_url(docker_ok: None) -> Iterator[str]:
    if EXTERNAL_REDIS:
        old = _set_env("REDIS_URL", EXTERNAL_REDIS)
        try:
            yield EXTERNAL_REDIS
        finally:
            _restore_env("REDIS_URL", old)
        return

    from testcontainers.redis import RedisContainer

    with RedisContainer(REDIS_IMAGE) as rc:
        url = f"redis://{rc.get_container_host_ip()}:{rc.get_exposed_port(6379)}/0"
        old = _set_env("REDIS_URL", url)
        try:
            yield url
        finally:
            _restore_env("REDIS_URL", old)


@pytest.fixture
async def redis_client(redis_url: str) -> AsyncIterator[Any]:
    """Her test boş bir Redis görür."""
    from redis.asyncio import Redis

    client = Redis.from_url(redis_url, decode_responses=True)
    await client.flushdb()
    try:
        yield client
    finally:
        await client.aclose()


@pytest.fixture
async def db_engine(postgres: PgInfo) -> AsyncIterator[Any]:
    from sqlalchemy.ext.asyncio import create_async_engine

    engine = create_async_engine(postgres.url(), pool_pre_ping=True)
    try:
        yield engine
    finally:
        await engine.dispose()


@pytest.fixture
async def pg_database(migrated_postgres: PgInfo) -> AsyncIterator[Any]:
    """Uygulamanın kendi `Database` nesnesi, migration'lı gerçek Postgres'e bağlı."""
    from app.db.session import Database

    db = Database(migrated_postgres.url())
    try:
        yield db
    finally:
        await db.dispose()


@pytest.fixture
async def checkpointer(migrated_postgres: PgInfo) -> AsyncIterator[Any]:
    """Oğuz'un Postgres checkpointer'ı (S2-OG-5), worker'daki gibi açılır."""
    from app.orchestrator.checkpointer import open_checkpointer

    async with open_checkpointer(migrated_postgres.url()) as saver:
        yield saver


@pytest.fixture
def tracer() -> Iterator[RecordingTracer]:
    rec = RecordingTracer()
    telemetry.set_tracer(rec)
    yield rec
    telemetry.set_tracer(None)


def _inner_provider() -> Any:
    """record modunda kasete yazılacak cevapları üreten sağlayıcı."""
    if os.getenv("LLM_CASSETTE_SEED", "").strip().lower() in {"1", "true", "yes"}:
        from tests.integration.seed import SeedProvider

        return SeedProvider()
    if not os.getenv("ANTHROPIC_API_KEY"):
        pytest.skip("record modu ANTHROPIC_API_KEY ister (ya da LLM_CASSETTE_SEED=1)")
    from app.llm.gateway import LiteLLMProvider

    return LiteLLMProvider()


@pytest.fixture(scope="module")
def cassette(request: pytest.FixtureRequest) -> Iterator[Any]:
    """Modül başına bir kaset: `pytestmark = pytest.mark.cassette("ad")` (varsayılan: modül adı).

    Modül kapsamlı olması önemli: record modunda modüldeki tüm testlerin çağrıları aynı
    dosyada birikir ve en sonda bir kez yazılır."""
    from tests.integration.cassette import CassetteProvider

    marker = request.node.get_closest_marker("cassette")
    name = marker.args[0] if marker else request.module.__name__.rsplit(".", 1)[-1]
    recording = os.getenv("LLM_CASSETTE", "replay").strip().lower() == "record"
    cas = CassetteProvider.load(name, inner=_inner_provider() if recording else None)
    yield cas
    cas.save()
    if cas.stale:
        warnings.warn(
            f"{cas.path.name} eskimiş ({len(cas.stale)} çağrı): "
            + "; ".join(cas.stale)
            + " → make record-cassettes",
            stacklevel=1,
        )
