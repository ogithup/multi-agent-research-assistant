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
| `test_infra_smoke.py` | pgvector/pg_trgm, Alembic upgrade↔downgrade + tek head, Redis Pub/Sub |
| `cassettes/*.json` | Kayıtlı cevaplar (elle düzenlemeyin) |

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
