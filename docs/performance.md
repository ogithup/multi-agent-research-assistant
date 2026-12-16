# Performans profili (S4-OG-1, NFR-01)

Kaynak: yerel veritabanındaki `job_events` kayıtları; LLM'e ücret ödeyen 34 gerçek iş
(`haiku` profili, çoğu `quick` derinlik, 30 Kasım – 13 Aralık 2026). `standard` ve `deep`
için ayrı bir ölçüm yok.

## Aşama süreleri (saniye)

Aşama süresi, aynı işteki paralel ajanların ilk başlangıcından son bitişine kadardır.

| Aşama | p50 | p95 |
|---|---|---|
| searcher | 24,6 | 65,7 |
| analyst | 14,7 | 24,6 |
| writer | 6,4 | 9,9 |
| reader | 5,2 | 16,3 |
| planner | 4,9 | 13,5 |

Uçtan uca süre 5 soruluk `quick` eval koşusunda p50 84 sn (hedef ≤ 180 sn).

## Bulgular

1. **Searcher en yavaş aşama.** `tools/arxiv.py` istekleri süreç genelinde 3 saniye arayla
   sıraya sokar. 4 alt soru × 3 sorgu = 12 arXiv isteği, yani yalnızca bekleme ~33 sn.
   `max_parallel_searchers` artırmak bunu kısaltmaz; arXiv'e giden istek sayısı azalmalı
   (Planner'ın kaynak türü seçimi).
2. **Gereksiz LLM çağrısı.** Planner alt sorularının %78'i 2 sorguyla geliyordu; Searcher
   üçüncüyü üretmek için her biri için ayrıca model çağırıyor.
3. **Takılan tek çağrı adımı tüketiyordu.** Çağrı zaman aşımı (120 sn) adım sınırına
   (120–180 sn) çok yakındı. Artık rol başına `role_timeout_s` var (`llm/models.yaml`).
4. **Kalıcı hatalar tekrarlanıyordu.** 400/401/403/404/413/422 artık aynı modelde tekrar
   denenmez; LiteLLM'in kendi retry'ları da kapalı.
5. **Reader kaynakları sırayla okuyor** (`agents/reader/`, sahibi Rumeysa). p95'i 16 sn;
   şimdilik acil değil, `deep` işlerde ilk bakılacak yer.

Bu değişikliklerin gerçek koşu süresine etkisi henüz ölçülmedi.

## Ölçümü tekrarlama

`docker compose -f infra/compose.yaml exec -T postgres psql -U mara -d mara` içinde:

```sql
with e as (
  select job_id, payload->>'agent' as agent, (payload->>'ts')::float as ended,
         (payload->>'duration_ms')::float / 1000 as seconds,
         (payload->>'cost_usd')::float as usd
  from job_events where type = 'agent_finished'
),
real_jobs as (select job_id from e group by job_id having sum(usd) > 0),
stage as (
  select job_id, agent, max(ended) - min(ended - seconds) as wall
  from e where job_id in (select job_id from real_jobs) group by job_id, agent
)
select agent, count(*),
       percentile_cont(0.5) within group (order by wall) as p50,
       percentile_cont(0.95) within group (order by wall) as p95
from stage group by agent order by p50 desc;
```
