# Yük testi (S4-FU-2 · sahibi: Furkan)

**Hedef (NFR-04):** v1.0'da 20 eşzamanlı iş; worker yatay ölçeklenir. LLM ve arama yok
(sahte koşucu, `USE_FAKE_RUNNER=true`), yani **0 $**. Ölçülen şey API + kuyruk + worker + Postgres +
Redis + SSE hattının dayanıklılığı.

## Çalıştırma

```bash
make load                       # 20 kullanıcı, 3 dk
make load users=40 duration=5m  # daha sert
```

`make load` şunları yapar:

1. Yığını yük katmanıyla kaldırır: `infra/compose.yaml` + `infra/load/compose.load.yaml`, `--scale worker=2`.
   - API `--reload` olmadan, 2 uvicorn süreciyle (prod'a yakın).
   - Ayrı kullanıcı (`load@mara.local`): geliştirici geçmişine iş yığılmaz.
   - Günlük $ kotası kapalı, iş adedi kotası SQL ile 1.000.000.
2. Locust'u başsız koşar (`uv tool run`, kurulum gerekmez).
3. `check_thresholds.py` ile eşikleri kontrol eder; tutmazsa çıkış kodu 1.

Çıktılar `infra/load/reports/<zaman>/` altında (repoya girmez): `mara_stats.csv`, `mara.html`
(grafikli Locust raporu), `mara_summary.md` (eşik tablosu). Bitince normal moda dönmek için `make up`.

## Sanal kullanıcı ne yapar?

`locustfile.py` → `ResearchUser`, gerçek bir kullanıcı gibi:

| Ağırlık | Görev | İstekler |
|---:|---|---|
| 10 | Araştırma yolculuğu | `POST /research` → `GET /research/{id}/events` (SSE, terminal olaya kadar) → `GET /research/{id}` → `GET /reports/{id}` → `GET /reports/{id}/trace` |
| 3 | Geçmişe bakmak | `GET /reports` |
| 1 | Sağlık | `GET /health` |

Her kullanıcı aynı anda tek iş yürütür: 20 kullanıcı = 20 eşzamanlı iş. HTTP isteklerinin yanında
üç iş ölçümü Locust tablosuna `JOB` türüyle eklenir:

| Ölçüm | Anlamı |
|---|---|
| `first SSE event` | POST'tan ilk SSE olayına kadar (NFR-03) |
| `job queued` | POST cevabından ilk olaya kadar: kuyrukta bekleme. Worker doyarsa burada görünür |
| `job completed` | POST'tan `completed` olayına kadar. `failed` / `cancelled` / zaman aşımı hata sayılır |

## Eşikler

| Kriter | Hedef | Değişken |
|---|---|---|
| NFR-02 CRUD uçları p95 | ≤ 300 ms | `LOAD_CRUD_P95_MS` |
| NFR-03 ilk SSE olayı p95 | ≤ 2 sn | `LOAD_FIRST_EVENT_P95_MS` |
| NFR-04 tamamlanan iş | ≥ 20 | `LOAD_MIN_JOBS` |
| NFR-05 iş başarı oranı | ≥ %95 | `LOAD_MIN_JOB_SUCCESS` |
| HTTP hata oranı | ≤ %1 | `LOAD_MAX_HTTP_FAIL` |

Diğer ayarlar: `LOAD_DEPTH` (varsayılan `quick`), `LOAD_JOB_TIMEOUT_S` (120).

## Bilinmesi gerekenler

- **Worker kapasitesi:** `WorkerSettings.max_jobs = 10` (`backend/app/workers/worker.py`). Tek worker
  aynı anda 10 iş koşar; 20 eşzamanlı iş için 2 kopya gerekir (`--scale worker=2`, prod'da
  `fly scale count worker=2`). Tek worker'la denemek için `compose.load.yaml`'ı kullanmadan
  `users=20` koşun: fazlası kuyrukta bekler ve `job queued` süresi uzar.
- **Kota:** Tek kullanıcı günde 20 iş açabiliyor (`users.quota`). `make load` yük kullanıcısının kotasını
  açar; elle koşarken bunu yapmazsanız 21. işten sonra 429 alırsınız.
- **Sahte koşucu hızlı:** İşler saniyeler içinde biter, yani bu test gerçek LLM süresini değil,
  altyapının eşzamanlılığını ölçer. Gerçek süre ve maliyet eval'de (`make eval`) ölçülür.
- **Langfuse kapalı:** Yük katmanı `TELEMETRY_ENABLED=false` ayarlar. Langfuse ayakta değilken her iş
  sonunda trace gönderimi zaman aşımına kadar bekliyor; ilk koşuda bu yüzden işler 36-180 sn sürdü,
  ilk SSE olayı p95 44 sn ve başarı %56 çıktı. Telemetri kapalıyken aynı test 5/5 eşiği geçti
  (19.12.2026: 20 kullanıcı, 3 dk, 1038 iş, %100 başarı, ilk SSE olayı p95 0,34 sn).
- **Port:** 8000 başka bir uygulamada doluysa `make load API_PORT=8099`.

## Elle (make olmadan)

```bash
docker compose -f infra/compose.yaml -f infra/load/compose.load.yaml --env-file .env up -d --build --scale worker=2 api worker
curl -fs "http://localhost:8000/api/v1/reports?page_size=1" >/dev/null
docker compose -f infra/compose.yaml exec -T postgres sh -c \
  'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -c "UPDATE users SET quota = 1000000 WHERE email = '\''load@mara.local'\'';"'
uv tool run --from "locust>=2.32,<3" locust -f infra/load/locustfile.py --headless -u 20 -r 5 -t 3m \
  --host http://localhost:8000 --csv infra/load/reports/elle/mara --html infra/load/reports/elle/mara.html
python infra/load/check_thresholds.py infra/load/reports/elle/mara
```

Arayüzle izlemek için `--headless` olmadan koşun: http://localhost:8089

Güvenlik taramaları ve OWASP ASVS L1 listesi: `infra/security/ASVS-L1.md`, `make security`.
