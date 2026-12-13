"""Dayanıklılık testleri için ayrı süreçte koşan ARQ worker'ı (S3-FU-3).

Üretimdeki `app.workers.worker` ile aynı: gerçek arq kuyruğu, `job_service`, graph v1,
Postgres checkpointer, Redis iptal bayrağı ve Pub/Sub. Tek fark: LLM cevapları kasetten,
araçlar fixture'dan gelir (ağ ve anahtar yok), ve testin süreci öldürebilmesi için bir
rolün çağrısı bilerek bekletilebilir.

    python -m arq tests.integration.stack_worker.WorkerSettings

Env:
  IT_CASSETTE        kaset adı (varsayılan worker_e2e)
  IT_SLOW_ROLE       bu rolün LLM çağrısı IT_SLOW_S saniye bekler (ör. writer)
  IT_SLOW_S          bekleme (varsayılan 3600: "takıldı", test süreci öldürür)
  IT_CALL_LOG        her LLM çağrısı buraya "<zaman> <olay> <rol>" satırı olarak yazılır
  IT_ARQ_JOB_TIMEOUT arq job_timeout (sn). Ölen worker'ın işini başka worker'ın alması
                     in_progress anahtarının (job_timeout + 10 sn) dolmasını bekler.
"""

from __future__ import annotations

import asyncio
import os
import time
from typing import Any, ClassVar

from app import telemetry
from app.llm import LLMGateway
from app.services.runner import ResearchJobInput, graph_runner
from app.workers import worker as real
from tests.integration.cassette import CassetteProvider
from tests.integration.fixture_tools import fixture_registry


def _log(event: str, role: str | None) -> None:
    path = os.getenv("IT_CALL_LOG")
    if not path:
        return
    with open(path, "a", encoding="utf-8") as fh:
        fh.write(f"{time.time():.3f} {event} {role}\n")
        fh.flush()
        os.fsync(fh.fileno())


class SlowCassette:
    """Kaset sağlayıcı + çağrı günlüğü + isteğe bağlı bekletme."""

    def __init__(self, inner: Any) -> None:
        self.inner = inner
        self.slow_role = os.getenv("IT_SLOW_ROLE") or None
        self.slow_s = float(os.getenv("IT_SLOW_S", "3600"))

    async def generate(self, **kw: Any) -> Any:
        role = telemetry.current_llm_role()
        _log("call", role)
        if role == self.slow_role:
            try:
                await asyncio.sleep(self.slow_s)
            except asyncio.CancelledError:
                _log("interrupted", role)  # iptal, bekleyen çağrıyı gerçekten kesti mi?
                raise
        return await self.inner.generate(**kw)


async def startup(ctx: dict[str, Any]) -> None:
    await real.startup(ctx)  # DB, Redis, iptal bayrağı, publisher, checkpointer — üretimdeki gibi

    def llm_factory(job: ResearchJobInput) -> Any:
        cassette = CassetteProvider.load(os.getenv("IT_CASSETTE", "worker_e2e"))
        gateway = LLMGateway(SlowCassette(cassette), budget_usd=job.params.max_budget_usd)
        return telemetry.instrument_gateway(gateway)

    ctx["runner"] = graph_runner(
        llm_factory=llm_factory,
        tools=fixture_registry().registry,
        cancel=ctx.get("cancel_signal"),
        checkpointer=ctx.get("checkpointer"),
    )
    _log("worker_started", None)


class WorkerSettings:
    """arq ayarları sınıfın kendi __dict__'inden okur (kalıtım görmez): hepsi açıkça yazılı."""

    functions: ClassVar[list[Any]] = real.WorkerSettings.functions
    on_startup = startup
    on_shutdown = real.WorkerSettings.on_shutdown
    redis_settings = real.WorkerSettings.redis_settings
    max_jobs = real.WorkerSettings.max_jobs
    max_tries = real.WorkerSettings.max_tries
    keep_result = real.WorkerSettings.keep_result
    job_timeout = int(os.getenv("IT_ARQ_JOB_TIMEOUT", "8"))
    poll_delay = 0.1
