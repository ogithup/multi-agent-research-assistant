# Mimari

Araştırma sorusunu alt sorulara bölen, kaynakları paralel arayıp okuyan ve atıflı Markdown
rapor üreten çok ajanlı sistem. Yerelde `docker compose` ile çalışır ([ADR 0004](adr/0004-yerel-calisma.md)).

## Bileşenler

```
web (Next.js) ──HTTP/SSE──> api (FastAPI) ──kuyruk──> worker (ARQ) ──> LangGraph
                               │                          │
                               └──── PostgreSQL + pgvector, Redis, MinIO ────┘
worker ──> LLM (LiteLLM), arama API'leri, Ollama (bge-m3, makinede), Langfuse
```

| Parça | Klasör | Sahibi |
|---|---|---|
| Orkestrasyon, Planner, LLM gateway | `backend/app/orchestrator`, `agents/planner`, `llm` | Oğuz |
| Araçlar, Searcher, Reader, RAG | `tools`, `agents/searcher`, `agents/reader`, `rag` | Rumeysa |
| Analyst, Critic, Writer | `agents/analyst`, `agents/critic`, `agents/writer` | Macide |
| API, veri, worker, hafıza | `api`, `services`, `models`, `workers`, `memory` | Muhammed |
| Arayüz | `frontend` | Ezgi |
| Altyapı, CI, eval, telemetri | `infra`, `.github`, `evals`, `telemetry` | Furkan |

## Akış

```
planner -> (plan onayı) -> searcher x N -> reader -> analyst -> (critic) -> writer
```

- Searcher'lar LangGraph `Send` ile paralel çalışır (en fazla 6).
- Critic `approve`, `need_evidence` (hedefli yeniden arama) veya `reanalyze` kararı verir;
  tur sayısı `max_critic_rounds` ile sınırlıdır.
- Her ajanın süre sınırı vardır. Writer dışındaki bir ajanın hatası işi düşürmez.
- Ortak durum `ResearchState` (`orchestrator/state.py`), ajan çıktıları `contracts.py`
  modelleridir. Ajanlar registry'den adla bulunur ([ADR 0001](adr/0001-sozlesme-ve-klasor-sahipligi.md)).

## Dayanıklılık ve sınırlar

| Konu | Davranış |
|---|---|
| Çökme | Her adım sonrası Postgres checkpoint; aynı iş kaldığı yerden devam eder |
| İptal | Redis bayrağı; her düğümden önce ve çalışırken kontrol edilir |
| Bütçe | %90'da Critic atlanır, %100'de modelsiz kısmi rapor |
| Canlı ilerleme | Olaylar `job_events` tablosuna yazılır, Redis Pub/Sub ile SSE'ye gider |

## Özellik bayrakları (varsayılan kapalı)

`FEATURE_CRITIC`, `FEATURE_PLAN_APPROVAL`, `FEATURE_MEMORY`

## İlgili dokümanlar

[Karar kayıtları](adr/) · [API sözleşmesi](api/openapi.json) · [Prompt rehberi](prompts.md) ·
[Eval](../evals/README.md)
