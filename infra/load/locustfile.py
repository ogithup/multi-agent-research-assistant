"""MARA yük testi (S4-FU-2 · sahibi: Furkan). Ayrıntı: infra/load/README.md

Her sanal kullanıcı gerçek bir kullanıcı gibi davranır:
  POST /research → SSE akışını sonuna kadar dinler → raporu ve geçmişi açar → biraz bekler.
20 kullanıcı = aynı anda 20 iş (NFR-04). LLM ve arama yok: API USE_FAKE_RUNNER=true ile koşar.

Locust istatistiklerine HTTP isteklerinin yanında üç ölçüm eklenir (type=JOB):
  "first SSE event"  POST'tan ilk SSE olayına kadar geçen süre   (NFR-03: ≤ 2 sn)
  "job completed"    POST'tan completed olayına kadar geçen süre (başarısızsa hata sayılır)
  "job queued"       POST cevabı ile ilk olay arası (kuyrukta bekleme; worker doygunluğu)

Çalıştırma (repo kökünden): make load   ·   elle: infra/load/README.md
"""

from __future__ import annotations

import json
import os
import random
import time
from typing import Any

from locust import HttpUser, between, task
from locust.env import Environment

DEPTH = os.environ.get("LOAD_DEPTH", "quick")
JOB_TIMEOUT_S = float(os.environ.get("LOAD_JOB_TIMEOUT_S", "120"))
TERMINAL = {"completed", "failed", "cancelled"}

QUESTIONS = [
    "Hafif yüz tanıma modellerini LFW ve IJB-C üzerinde karşılaştır.",
    "Çok ajanlı sistemlerde kaynak doğrulamanın avantajları nelerdir?",
    "Retrieval-augmented generation değerlendirme metrikleri nelerdir?",
    "Küçük dil modellerinde quantization doğruluğu nasıl etkiler?",
    "Vektör veritabanlarında HNSW ve IVF indekslerini karşılaştır.",
]


def _fire(env: Environment, name: str, started: float, exc: Exception | None = None) -> None:
    env.events.request.fire(
        request_type="JOB",
        name=name,
        response_time=(time.perf_counter() - started) * 1000,
        response_length=0,
        exception=exc,
        context={},
    )


class JobError(Exception):
    """İş başarısız bitti, zaman aşımına uğradı ya da akış kesildi."""


class ResearchUser(HttpUser):
    wait_time = between(1, 3)

    @task(10)
    def research_journey(self) -> None:
        question = f"{random.choice(QUESTIONS)} (yük testi {random.randint(1, 10**9)})"  # noqa: S311
        started = time.perf_counter()

        with self.client.post(
            "/api/v1/research",
            json={"question": question, "depth": DEPTH},
            name="POST /research",
            catch_response=True,
        ) as res:
            if res.status_code != 202:
                res.failure(f"{res.status_code}: {res.text[:200]}")
                return
            job_id = res.json()["job_id"]
        accepted = time.perf_counter()

        report_id = self._follow_events(job_id, started, accepted)

        self.client.get(f"/api/v1/research/{job_id}", name="GET /research/{id}")
        if report_id:
            self.client.get(f"/api/v1/reports/{report_id}", name="GET /reports/{id}")
            self.client.get(f"/api/v1/reports/{report_id}/trace", name="GET /reports/{id}/trace")

    @task(3)
    def browse_history(self) -> None:
        self.client.get("/api/v1/reports?page=1&page_size=20", name="GET /reports")

    @task(1)
    def health(self) -> None:
        self.client.get("/api/v1/health", name="GET /health")

    def _follow_events(self, job_id: str, started: float, accepted: float) -> str | None:
        """SSE akışını terminal olaya kadar okur; rapor id'sini döner."""
        env = self.environment
        first_seen = False
        event_type: str | None = None
        report_id: str | None = None
        outcome: str | None = None
        deadline = time.perf_counter() + JOB_TIMEOUT_S
        try:
            with self.client.get(
                f"/api/v1/research/{job_id}/events",
                name="SSE /research/{id}/events",
                stream=True,
                timeout=(10, JOB_TIMEOUT_S),
                headers={"Accept": "text/event-stream"},
                catch_response=True,
            ) as res:
                if res.status_code != 200:
                    res.failure(f"SSE {res.status_code}")
                    _fire(env, "job completed", started, JobError(f"SSE {res.status_code}"))
                    return None
                res.success()
                for raw in res.iter_lines(decode_unicode=True):
                    if time.perf_counter() > deadline:
                        break
                    if not raw:
                        continue
                    if raw.startswith("event:"):
                        event_type = raw.partition(":")[2].strip()
                        if not first_seen:
                            first_seen = True
                            _fire(env, "first SSE event", started)
                            _fire(env, "job queued", accepted)
                    elif raw.startswith("data:") and event_type in TERMINAL:
                        outcome = event_type
                        payload: dict[str, Any] = json.loads(raw.partition(":")[2] or "{}")
                        report_id = payload.get("report_id")
                        break
        except Exception as exc:  # ağ kopması, okuma zaman aşımı
            _fire(env, "job completed", started, JobError(f"akış kesildi: {exc!r}"))
            return None

        if outcome == "completed":
            _fire(env, "job completed", started)
            return report_id
        reason = outcome or f"{JOB_TIMEOUT_S:.0f} sn içinde bitmedi"
        _fire(env, "job completed", started, JobError(reason))
        return None
