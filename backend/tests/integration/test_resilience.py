"""Dayanıklılık testleri (S3-FU-3): gerçek süreçler, gerçek Postgres + Redis.

API (uvicorn) ve worker (arq) AYRI SÜREÇLERDE çalışır; test onlara dışarıdan, kullanıcı gibi
HTTP ile konuşur ve worker'ı gerçekten öldürür (SIGKILL). LLM kasetten, araçlar fixture'dan.

| Gereksinim | Test | Eşik |
|---|---|---|
| NFR-06 | worker iş ortasında ölür → yeni worker checkpoint'ten devam eder | planner tekrar koşmaz |
| NFR-03 | işi başlattıktan sonra ilk SSE olayı | ≤ 2 sn |
| FR-16  | koşan işte iptal → iş durur, bekleyen LLM çağrısı kesilir | ≤ 5 sn |

Süreler testin çıktısına yazılır (`-s` ile görünür) ve `RESILIENCE_REPORT` env'i verilirse
JSON olarak o dosyaya eklenir (S3-FU-4 panelinde kullanılır).
"""

from __future__ import annotations

import asyncio
import json
import os
import signal
import socket
import subprocess
import sys
import time
from collections.abc import AsyncIterator, Awaitable, Callable, Iterator
from pathlib import Path
from typing import Any

import httpx
import pytest
from sqlalchemy import select

from app.models import JobEvent, Report
from tests.integration.conftest import BACKEND, PgInfo
from tests.integration.fixture_tools import load_scenario

QUESTION = load_scenario()["query"]
BODY = {"question": QUESTION, "source_types": ["web"], "lang": "tr"}  # = kasetteki akış

FIRST_EVENT_MAX_S = 2.0  # NFR-03
CANCEL_MAX_S = 5.0  # FR-16
ARQ_JOB_TIMEOUT_S = 8  # ölü worker'ın işi job_timeout + 10 sn sonra yeniden alınır
RECOVERY_MAX_S = ARQ_JOB_TIMEOUT_S + 10 + 30


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _record(name: str, **values: Any) -> None:
    print(f"\n[resilience] {name}: {json.dumps(values, ensure_ascii=False)}")
    path = os.getenv("RESILIENCE_REPORT")
    if path:
        with open(path, "a", encoding="utf-8") as fh:
            fh.write(json.dumps({"test": name, "ts": time.time(), **values}) + "\n")


async def _wait_for[T](
    check: Callable[[], Awaitable[T | None]], within_s: float, what: str, interval: float = 0.1
) -> T:
    deadline = time.monotonic() + within_s
    while time.monotonic() < deadline:
        value = await check()
        if value:
            return value
        await asyncio.sleep(interval)
    raise AssertionError(f"{within_s:g} sn içinde olmadı: {what}")


def _calls(log: Path) -> list[tuple[float, str, str]]:
    if not log.exists():
        return []
    out = []
    for line in log.read_text(encoding="utf-8").splitlines():
        ts, event, role = line.split(" ", 2)
        out.append((float(ts), event, role))
    return out


@pytest.fixture
def stack_env(migrated_postgres: PgInfo, redis_url: str, redis_client: Any) -> dict[str, str]:
    """API ve worker süreçlerinin ortak env'i. redis_client: her test boş Redis (kuyruk dahil)."""
    env = {k: v for k, v in os.environ.items() if not k.startswith(("LLM_", "FEATURE_", "IT_"))}
    env.update(
        APP_ENV="dev",  # "test" API'de arq havuzunu açmaz
        DATABASE_URL=migrated_postgres.url(),
        REDIS_URL=redis_url,
        USE_FAKE_RUNNER="false",
        TELEMETRY_ENABLED="false",
        LOG_JSON="true",
        LOG_LEVEL="WARNING",
        JOB_TIMEOUT_SECONDS="60",
        IT_ARQ_JOB_TIMEOUT=str(ARQ_JOB_TIMEOUT_S),
        PYTHONPATH=str(BACKEND),
    )
    return env


class Proc:
    def __init__(self, args: list[str], env: dict[str, str], log: Path) -> None:
        self.log = log
        self._fh = log.open("w", encoding="utf-8")
        self.p = subprocess.Popen(  # noqa: S603 - sabit komut
            [sys.executable, "-m", *args],
            cwd=BACKEND,
            env=env,
            stdout=self._fh,
            stderr=subprocess.STDOUT,
        )

    def kill(self) -> None:
        """SIGKILL: temizlik yok, shutdown hook'u yok — makine çökmüş gibi."""
        if self.p.poll() is None:
            self.p.send_signal(signal.SIGKILL)
            self.p.wait(10)

    def stop(self) -> None:
        if self.p.poll() is None:
            self.p.terminate()
            try:
                self.p.wait(10)
            except subprocess.TimeoutExpired:
                self.kill()
        self._fh.close()

    def tail(self, n: int = 40) -> str:
        return "\n".join(self.log.read_text(encoding="utf-8").splitlines()[-n:])


@pytest.fixture
def api(stack_env: dict[str, str], tmp_path: Path) -> Iterator[str]:
    port = _free_port()
    proc = Proc(
        ["uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", str(port)],
        stack_env,
        tmp_path / "api.log",
    )
    base = f"http://127.0.0.1:{port}"
    deadline = time.monotonic() + 60
    while time.monotonic() < deadline:
        if proc.p.poll() is not None:
            pytest.fail(f"API açılmadı:\n{proc.tail()}")
        try:
            if httpx.get(f"{base}/api/v1/health", timeout=1).status_code == 200:
                break
        except httpx.HTTPError:
            pass
        time.sleep(0.2)
    else:
        proc.stop()
        pytest.fail(f"API 60 sn'de açılmadı:\n{proc.tail()}")
    try:
        yield base
    finally:
        proc.stop()


@pytest.fixture
def workers(stack_env: dict[str, str], tmp_path: Path) -> Iterator[Callable[..., Proc]]:
    started: list[Proc] = []

    def start(name: str, **extra: str) -> Proc:
        env = {**stack_env, "IT_CALL_LOG": str(tmp_path / f"{name}.calls"), **extra}
        proc = Proc(
            ["arq", "tests.integration.stack_worker.WorkerSettings"], env, tmp_path / f"{name}.log"
        )
        started.append(proc)
        return proc

    yield start
    for proc in started:
        proc.stop()


@pytest.fixture
async def client(api: str) -> AsyncIterator[httpx.AsyncClient]:
    async with httpx.AsyncClient(base_url=api, timeout=10) as c:
        yield c


async def _status(client: httpx.AsyncClient, job_id: str) -> dict[str, Any]:
    r = await client.get(f"/api/v1/research/{job_id}")
    r.raise_for_status()
    return dict(r.json())


async def _start_job(client: httpx.AsyncClient) -> str:
    r = await client.post("/api/v1/research", json=BODY)
    assert r.status_code in (200, 201, 202), r.text
    return str(r.json()["job_id"])


async def _worker_up(log: Path) -> bool:
    return any(e == "worker_started" for _, e, _ in _calls(log))


async def _wait_worker(proc: Proc, calls: Path) -> None:
    try:
        await _wait_for(lambda: _worker_up(calls), 30, "worker açıldı")
    except AssertionError:
        raise AssertionError(f"worker açılmadı:\n{proc.tail()}") from None


async def test_killed_worker_job_resumes_from_checkpoint(
    client: httpx.AsyncClient,
    workers: Callable[..., Proc],
    pg_database: Any,
    tmp_path: Path,
) -> None:
    """NFR-06: worker writer'dayken SIGKILL → ikinci worker işi checkpoint'ten bitirir."""
    a = workers("a", IT_SLOW_ROLE="writer")
    a_calls = tmp_path / "a.calls"
    await _wait_worker(a, a_calls)
    job_id = await _start_job(client)

    async def writer_started() -> bool:
        return any(r == "writer" for _, e, r in _calls(a_calls) if e == "call")

    await _wait_for(writer_started, 30, "worker A writer'a ulaştı")
    a.kill()
    killed_at = time.monotonic()
    assert (await _status(client, job_id))["status"] == "running"

    b = workers("b")
    b_calls = tmp_path / "b.calls"

    async def finished() -> dict[str, Any] | None:
        st = await _status(client, job_id)
        return st if st["status"] in {"completed", "failed", "cancelled"} else None

    try:
        st = await _wait_for(finished, RECOVERY_MAX_S, "iş ikinci worker'da bitti", interval=0.5)
    except AssertionError:
        raise AssertionError(f"worker B:\n{b.tail()}") from None
    recovery_s = time.monotonic() - killed_at

    assert st["status"] == "completed", st
    a_roles = [r for _, e, r in _calls(a_calls) if e == "call"]
    b_roles = [r for _, e, r in _calls(b_calls) if e == "call"]
    assert "planner" in a_roles
    # Checkpoint'ten devam: biten adımlar (planner, searcher, ...) yeniden koşmaz.
    assert "planner" not in b_roles and "writer" in b_roles, b_roles

    async with pg_database.session() as s:
        events = (
            await s.scalars(
                select(JobEvent).where(JobEvent.job_id == st["job_id"]).order_by(JobEvent.id)
            )
        ).all()
        report = await s.scalar(select(Report).where(Report.job_id == st["job_id"]))
    planner_starts = [
        e for e in events if e.type == "agent_started" and e.payload.get("agent") == "planner"
    ]
    assert len(planner_starts) == 1
    assert events[-1].type == "completed"
    assert report is not None and not report.partial and "## Kaynakça" in report.markdown
    _record(
        "worker_kill_resume",
        recovery_s=round(recovery_s, 2),
        arq_in_progress_s=ARQ_JOB_TIMEOUT_S + 10,
        llm_calls_first=len(a_roles),
        llm_calls_after_resume=len(b_roles),
    )


async def test_first_sse_event_within_two_seconds(
    client: httpx.AsyncClient, workers: Callable[..., Proc], tmp_path: Path
) -> None:
    """NFR-03: POST'tan ilk ilerleme olayının istemciye ulaşmasına kadar ≤ 2 sn."""
    w = workers("w")
    await _wait_worker(w, tmp_path / "w.calls")

    t0 = time.monotonic()
    job_id = await _start_job(client)
    first: dict[str, Any] = {}
    async with (
        asyncio.timeout(15),
        client.stream("GET", f"/api/v1/research/{job_id}/events") as resp,
    ):
        assert resp.status_code == 200
        event = None
        async for line in resp.aiter_lines():
            if line.startswith("event:"):
                event = line.split(":", 1)[1].strip()
            elif line.startswith("data:") and event and event != "ping":
                first = {"event": event, "data": json.loads(line.split(":", 1)[1])}
                break
    first_s = time.monotonic() - t0
    _record("first_sse_event", seconds=round(first_s, 3), event=first.get("event"))
    assert first.get("event") == "agent_started"
    assert first_s <= FIRST_EVENT_MAX_S, f"ilk olay {first_s:.2f} sn sürdü"


async def test_cancel_stops_running_job_within_five_seconds(
    client: httpx.AsyncClient, workers: Callable[..., Proc], pg_database: Any, tmp_path: Path
) -> None:
    """FR-16: planner'ın LLM çağrısı sürerken iptal → çağrı kesilir, iş cancelled, rapor yok."""
    w = workers("w", IT_SLOW_ROLE="planner")
    calls = tmp_path / "w.calls"
    await _wait_worker(w, calls)
    job_id = await _start_job(client)

    async def planner_waiting() -> bool:
        return any(r == "planner" for _, e, r in _calls(calls) if e == "call")

    await _wait_for(planner_waiting, 30, "planner çağrısı başladı")
    t0 = time.monotonic()
    wall0 = time.time()
    r = await client.post(f"/api/v1/research/{job_id}/cancel")
    assert r.status_code in (200, 202), r.text

    async def cancelled() -> bool:
        return (await _status(client, job_id))["status"] == "cancelled"

    await _wait_for(cancelled, 15, "iş cancelled oldu")
    cancel_s = time.monotonic() - t0
    interrupted = [ts for ts, e, r in _calls(calls) if e == "interrupted" and r == "planner"]
    assert interrupted, "bekleyen LLM çağrısı kesilmedi (iş arkada para harcamaya devam eder)"
    interrupt_s = interrupted[0] - wall0

    await asyncio.sleep(1.5)  # iptalden sonra yeni LLM çağrısı yapılmıyor mu?
    late = [r for ts, e, r in _calls(calls) if e == "call" and ts > interrupted[0]]
    assert late == [], f"iptalden sonra LLM çağrısı: {late}"
    async with pg_database.session() as s:
        report = await s.scalar(select(Report).where(Report.job_id == job_id))
    assert report is None

    _record("cancel_running_job", seconds=round(cancel_s, 3), llm_interrupt_s=round(interrupt_s, 3))
    assert cancel_s <= CANCEL_MAX_S, f"iptal {cancel_s:.2f} sn sürdü"
    assert interrupt_s <= CANCEL_MAX_S
