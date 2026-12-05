"""Prometheus metrik tanımları (NFR-14). /metrics uç noktası (Muhammed, S2-MU-4)
`render()` ile bu kayıt defterini döner.

Not: ARQ worker ayrı süreçtir; metriklerini `start_worker_metrics_server(9100)`
ile kendi portundan yayınlar (Prometheus iki hedefi de çeker).
"""

from __future__ import annotations

from prometheus_client import (
    CONTENT_TYPE_LATEST,
    CollectorRegistry,
    Counter,
    Gauge,
    Histogram,
    generate_latest,
    start_http_server,
)
from prometheus_client import (
    gc_collector as _gc,
)
from prometheus_client import (
    platform_collector as _platform,
)
from prometheus_client import (
    process_collector as _process,
)

REGISTRY = CollectorRegistry(auto_describe=True)
_process.ProcessCollector(registry=REGISTRY)
_platform.PlatformCollector(registry=REGISTRY)
_gc.GCCollector(registry=REGISTRY)

_NS = "mara"

JOBS_TOTAL = Counter(
    "research_jobs_total",
    "Biten araştırma job'ları",
    ["status"],
    namespace=_NS,
    registry=REGISTRY,
)
JOB_DURATION = Histogram(
    "research_job_duration_seconds",
    "Job süresi (NFR-01: p50≤180, p95≤360)",
    ["depth"],
    namespace=_NS,
    registry=REGISTRY,
    buckets=(15, 30, 60, 90, 120, 180, 240, 360, 480, 600, 900),
)
JOB_COST = Histogram(
    "research_job_cost_usd",
    "Job başına toplam maliyet (NFR-09: ≤1$)",
    ["depth"],
    namespace=_NS,
    registry=REGISTRY,
    buckets=(0.05, 0.1, 0.2, 0.3, 0.5, 0.8, 1.0, 1.5, 2.0),
)
JOBS_RUNNING = Gauge(
    "research_jobs_running",
    "Şu an çalışan job sayısı",
    namespace=_NS,
    registry=REGISTRY,
)
QUEUE_LENGTH = Gauge(
    "job_queue_length",
    "Kuyrukta bekleyen job",
    namespace=_NS,
    registry=REGISTRY,
)
AGENT_DURATION = Histogram(
    "agent_step_duration_seconds",
    "Ajan adımı süresi",
    ["agent"],
    namespace=_NS,
    registry=REGISTRY,
    buckets=(0.5, 1, 2, 5, 10, 20, 30, 60, 120, 240),
)
AGENT_ERRORS = Counter(
    "agent_errors_total",
    "Ajan hataları",
    ["agent", "error_code"],
    namespace=_NS,
    registry=REGISTRY,
)
CRITIC_ROUNDS = Histogram(
    "critic_rounds",
    "Job başına Critic tur sayısı",
    namespace=_NS,
    registry=REGISTRY,
    buckets=(0, 1, 2, 3),
)
LLM_TOKENS = Counter(
    "llm_tokens_total",
    "LLM token kullanımı",
    ["role", "model", "direction"],
    namespace=_NS,
    registry=REGISTRY,
)
LLM_COST = Counter(
    "llm_cost_usd_total",
    "LLM maliyeti ($)",
    ["role", "model"],
    namespace=_NS,
    registry=REGISTRY,
)
LLM_LATENCY = Histogram(
    "llm_call_duration_seconds",
    "LLM çağrı gecikmesi",
    ["role", "model"],
    namespace=_NS,
    registry=REGISTRY,
    buckets=(0.25, 0.5, 1, 2, 4, 8, 16, 32, 64),
)
LLM_ERRORS = Counter(
    "llm_errors_total",
    "LLM çağrı hataları",
    ["role", "model"],
    namespace=_NS,
    registry=REGISTRY,
)


def observe_job(
    *, status: str, depth: str, duration_s: float, cost_usd: float, critic_rounds: int | None = None
) -> None:
    JOBS_TOTAL.labels(status=status).inc()
    JOB_DURATION.labels(depth=depth).observe(duration_s)
    JOB_COST.labels(depth=depth).observe(cost_usd)
    if critic_rounds is not None:
        CRITIC_ROUNDS.observe(critic_rounds)


def record_llm_usage(
    *,
    role: str,
    model: str,
    input_tokens: int,
    output_tokens: int,
    cost_usd: float,
    latency_s: float,
    error: bool = False,
) -> None:
    LLM_TOKENS.labels(role=role, model=model, direction="input").inc(input_tokens)
    LLM_TOKENS.labels(role=role, model=model, direction="output").inc(output_tokens)
    LLM_COST.labels(role=role, model=model).inc(cost_usd)
    LLM_LATENCY.labels(role=role, model=model).observe(latency_s)
    if error:
        LLM_ERRORS.labels(role=role, model=model).inc()


def render() -> tuple[bytes, str]:
    """(gövde, content-type) — FastAPI: Response(content=body, media_type=ctype)."""
    return generate_latest(REGISTRY), CONTENT_TYPE_LATEST


_started_ports: set[int] = set()


def start_worker_metrics_server(port: int = 9100) -> None:
    """Start the metrics HTTP server once per process and port.

    `arq --watch` re-runs the worker's startup hook inside the same process after a code
    change; binding the port again would crash it with "Address already in use" and leave
    the worker alive but idle.
    """
    if port in _started_ports:
        return
    start_http_server(port, registry=REGISTRY)
    _started_ports.add(port)
