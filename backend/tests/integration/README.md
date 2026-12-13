# Entegrasyon testleri (S2-FU-1 · sahibi: Furkan)

Gerçek **Postgres (pgvector, Alembic migration'lı)** ve **Redis** konteynerleri (testcontainers),
gerçek **graph v1**, ajanlar, LLM gateway, Postgres checkpointer, `execute_research_job`,
`job_events` ve Redis Pub/Sub. LLM cevapları **kasetten**, araçlar **fixture'dan**.
Ağ ve API anahtarı gerekmez.

```bash
make test-integration        # Docker Desktop açık olmalı; yoksa testler SKIP olur
make test                    # birim testler: bu klasör otomatik atlanır
```

| Dosya | Ne işe yarar |
|---|---|
| `conftest.py` | `postgres`, `migrated_postgres`, `pg_database`, `checkpointer`, `redis_url`, `redis_client`, `db_engine`, `tracer`, `cassette` |
| `cassette.py` | `CassetteProvider`: kayıtlı LLM cevapları (replay / record) |
| `seed.py` | `SeedProvider`: kaseti anahtarsız üretmek için sentetik cevaplar |
| `fixture_tools.py` | Rumeysa'nın `tests/fixtures/sources` verisiyle `web_search` / `fetch` / `pdf` |
| `test_worker_e2e.py` | Worker yolu uçtan uca, trace ağacı, checkpoint'ten devam, iptal, erişilemeyen kaynak, LLM kesintisi |
| `test_resilience.py` | **S3-FU-3**: API ve worker ayrı süreçte; worker SIGKILL → checkpoint'ten devam (NFR-06), ilk SSE olayı ≤ 2 sn (NFR-03), iptal ≤ 5 sn (FR-16) |
| `stack_worker.py` | `test_resilience.py`'nin alt süreç worker'ı: üretim worker'ı + kaset LLM + bekletilebilir rol |
| `test_infra_smoke.py` | pgvector/pg_trgm, Alembic upgrade↔downgrade + tek head, Redis Pub/Sub |
| `cassettes/*.json` | Kayıtlı cevaplar (elle düzenlemeyin) |

## Docker'sız çalıştırma

Hazır bir Postgres (pgvector kurulu) ve Redis varsa testcontainers yerine onları kullanın:

```bash
IT_POSTGRES_URL=postgresql://mara:mara@localhost:5432/mara_it \
IT_REDIS_URL=redis://localhost:6379/15 make test-integration
```

Bu DB ve Redis DB'si testlerde silinir; geliştirme verinizin olduğu DB'yi vermeyin.

## Dayanıklılık ölçümleri

`test_resilience.py` süreleri `-s` ile basar; `RESILIENCE_REPORT=dosya.jsonl` verilirse JSON olarak
da yazar. Ölü worker'ın işi, arq'ın `in_progress` anahtarı (job_timeout + 10 sn) dolunca başka
worker'a geçer. Testte job_timeout 8 sn; **üretimde 630 sn olduğu için çöken bir iş ~11 dk sonra
devam eder.**

## Kasetler

| Komut | Ne yapar |
|---|---|
| `make seed-cassettes` | Anahtarsız. İstemler gerçek akıştan, cevaplar `seed.py`'den. Akış/sözleşme testi için yeterli |
| `make record-cassettes` | `ANTHROPIC_API_KEY` ile gerçek model cevapları (birkaç sent) |

Prompt'lar değişince test yine geçer ama şu uyarıyı basar:
`worker_e2e.json eskimiş (...) → make record-cassettes`. Akışa yeni bir LLM çağrısı eklenirse
`CassetteMissError` verir. İkisinde de kaseti yeniden üretip diff'i commit edin.
`LLM_CASSETTE_STRICT=1` eskimiş kaseti hataya çevirir.

Yeni bir ajan (ör. Analyst) seed modunda `NotImplementedError` verirse `seed.py`'ye o rolün
şemasına uygun bir dal ekleyin.

## Yeni test eklemek

```python
pytestmark = pytest.mark.cassette("benim_testim")  # cassettes/benim_testim.json


async def test_x(cassette, pg_database, redis_client, checkpointer, tracer): ...
```
