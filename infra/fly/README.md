# Staging ortamı — Fly.io (S2-FU-3 · sahibi: Furkan)

`main`'e merge edilen her commit, CI yeşil biterse otomatik olarak staging'e çıkar
(`.github/workflows/deploy.yml`). Bu sayfa **bir kerelik kurulum** ve işletme notlarıdır.

```
             https://mara-staging-web.fly.dev        https://mara-staging-api.fly.dev
  tarayıcı ─────────────► web (Next.js) ───────────► api (FastAPI, SSE) ─┐
                                                         │  ARQ kuyruğu   │ Langfuse SDK
                                                         ▼                ▼
             özel ağ (.internal) ◄──────────────── worker (graph)   langfuse (v2, https)
             ├─ mara-staging-db     Postgres 16 + pgvector (volume) ─┘
             └─ mara-staging-redis  Redis 7 (volume, şifreli)
```

| Uygulama | Dosya | Makine | Not |
|---|---|---|---|
| `mara-staging-api` | `api.fly.toml` | app 512 MB + worker 1 GB | aynı imaj, iki process; `release_command` = Alembic |
| `mara-staging-web` | `web.fly.toml` | 512 MB, boştayken durur | `output: "standalone"` gerekir |
| `mara-staging-db` | `db.fly.toml` | 512 MB + 3 GB volume | sadece özel ağ |
| `mara-staging-redis` | `redis.fly.toml` | 256 MB + 1 GB volume | sadece özel ağ, şifreli |
| `mara-staging-langfuse` | `langfuse.fly.toml` | 1 GB, boştayken durur | v2, aşağıdaki nota bakın |

Tahmini maliyet ayda ~15–20 $ (fiyatlar için fly.io/pricing'e bakın). Fly kayıt için kart ister.

> **Neden Langfuse Cloud değil?** Langfuse Cloud 16 Kasım 2026'dan beri v4 çalışıyor ve
> Python SDK v2'yi reddediyor. Backend `langfuse>=2.50,<3` kullanıyor, bu yüzden lokaldeki
> `langfuse:2` imajını staging'de de kendimiz çalıştırıyoruz. SDK yükseltmesi ayrı bir iş.

---

## 1) Hazırlık (PowerShell)

```powershell
iwr https://fly.io/install.ps1 -useb | iex     # flyctl
fly auth login
fly orgs create mara-staging                    # ayrı org: deploy token'ı sadece bunu görür
```

Rastgele şifre üretmek için (her biri için ayrı çalıştırın):
```powershell
-join ((48..57)+(65..90)+(97..122) | Get-Random -Count 32 | % {[char]$_})
```

Uygulamaları oluşturun (isim alınmışsa sonuna ek koyun, bkz. §6):
```powershell
foreach ($a in "db","redis","langfuse","api","web") { fly apps create "mara-staging-$a" --org mara-staging }
```

## 2) Postgres

```powershell
fly volumes create pgdata -a mara-staging-db -r fra -s 3 --yes
fly secrets set -a mara-staging-db POSTGRES_PASSWORD=<DB_SIFRE> --stage
fly deploy --config infra/fly/db.fly.toml -a mara-staging-db
# Eklentiler + Langfuse DB'si (lokalde infra/postgres/init/01-init.sql'in yaptığı)
fly ssh console -a mara-staging-db -C "psql -U mara -d mara -c 'CREATE EXTENSION IF NOT EXISTS vector' -c 'CREATE EXTENSION IF NOT EXISTS pg_trgm' -c 'CREATE DATABASE langfuse'"
```

## 3) Redis ve Langfuse

```powershell
fly volumes create redisdata -a mara-staging-redis -r fra -s 1 --yes
fly secrets set -a mara-staging-redis REDIS_PASSWORD=<REDIS_SIFRE> --stage
fly deploy --config infra/fly/redis.fly.toml -a mara-staging-redis

fly secrets set -a mara-staging-langfuse --stage `
  DATABASE_URL="postgresql://mara:<DB_SIFRE>@mara-staging-db.internal:5432/langfuse" `
  NEXTAUTH_URL="https://mara-staging-langfuse.fly.dev" `
  NEXTAUTH_SECRET=<RASTGELE> SALT=<RASTGELE> `
  LANGFUSE_INIT_PROJECT_PUBLIC_KEY=pk-lf-staging-<RASTGELE> `
  LANGFUSE_INIT_PROJECT_SECRET_KEY=sk-lf-staging-<RASTGELE> `
  LANGFUSE_INIT_USER_EMAIL=<ekip e-postası> LANGFUSE_INIT_USER_NAME=mara `
  LANGFUSE_INIT_USER_PASSWORD=<RASTGELE>
fly deploy --config infra/fly/langfuse.fly.toml -a mara-staging-langfuse
```

## 4) API + worker sırları ve GitHub

```powershell
fly secrets set -a mara-staging-api --stage `
  DATABASE_URL="postgresql+asyncpg://mara:<DB_SIFRE>@mara-staging-db.internal:5432/mara" `
  REDIS_URL="redis://:<REDIS_SIFRE>@mara-staging-redis.internal:6379/0" `
  LANGFUSE_HOST="https://mara-staging-langfuse.fly.dev" `
  LANGFUSE_PUBLIC_KEY=<yukarıdaki pk-lf-staging-...> LANGFUSE_SECRET_KEY=<yukarıdaki sk-lf-staging-...> `
  ANTHROPIC_API_KEY=<...> TAVILY_API_KEY=<...> `
  CORS_ORIGINS="https://mara-staging-web.fly.dev" `
  JWT_SECRET=<rastgele 48+ karakter: python -c "import secrets; print(secrets.token_urlsafe(48))">

fly tokens create org mara-staging --name github-deploy --expiry 2160h   # 90 gün
```

GitHub → **Settings → Secrets and variables → Actions**:
- Secret `FLY_API_TOKEN` = yukarıdaki token (`FlyV1 ...` ile başlayan satırın tamamı)
- (İsimler farklıysa) Variables `FLY_API_APP`, `FLY_WEB_APP`

GitHub → **Settings → Environments → New environment** `staging` (deploy geçmişi ve URL burada görünür).

İlk deploy: Actions → **Deploy staging** → *Run workflow*. Sonra her merge'de kendiliğinden çalışır.

> **Langfuse anahtarı neden `https` adresiyle?** Langfuse boştayken durur; `.internal`
> adresi durmuş makineyi uyandırmaz, `fly.dev` adresi (Fly proxy) uyandırır.

## 5) Günlük kullanım

| İş | Komut |
|---|---|
| Loglar | `fly logs -a mara-staging-api` (worker dahil) |
| Sürümler / geri alma | `fly releases -a mara-staging-api --image` → `fly deploy -a mara-staging-api --image <önceki>` |
| DB'ye bağlan | `fly ssh console -a mara-staging-db -C "psql -U mara -d mara"` |
| Lokalden DB'ye tünel | `fly proxy 15432:5432 -a mara-staging-db` → `localhost:15432` |
| Sır değiştir | `fly secrets set -a mara-staging-api KEY=...` (makineler yeniden başlar) |
| Durdur (para harcamasın) | `fly scale count 0 -a mara-staging-api --process-group worker` |

**Güvenlik:** Auth Sprint 4'te geliyor; o zamana kadar staging URL'sini bilen herkes job
başlatabilir ve her job isteğinde `max_budget_usd` 5 $'a kadar seçilebilir. Önlemler:
Anthropic konsolunda **aylık harcama limiti** koyun, URL'yi ekip dışında paylaşmayın,
demo dışında `fly scale count 0 -a mara-staging-api --process-group worker` ile worker'ı
durdurun. Sadece arayüz göstermek için `USE_FAKE_RUNNER=true` (anahtar ve maliyet yok).

## 6) Uygulama adları alınmışsa

Fly'da adlar global olarak tekil. Örn. `mara-staging-api-grupa` kullandıysanız:
- GitHub Variables: `FLY_API_APP`, `FLY_WEB_APP`
- Sırlardaki `*.internal` / `*.fly.dev` host adlarını yeni adlarla yazın
- `db/redis/langfuse` için `fly deploy ... -a <yeni ad>` (toml'daki `app` satırı `-a` ile ezilir)

## Bağımlılıklar (diğer sahipler)

| Ne | Kim | Durum |
|---|---|---|
| `app/main.py` + `GET /api/v1/health` | Muhammed | main'de ✓ |
| `app.workers.worker.WorkerSettings` | Muhammed | main'de ✓ |
| `CORS_ORIGINS` env'i | Muhammed | main'de ✓ |
| `init_telemetry()` + `job_trace` + `instrument_gateway` | Muhammed | **eksik** → Langfuse'a trace gitmez (issue açıldı) |
| `next.config.ts` → `output: "standalone"` | Ezgi | **eksik** → web deploy atlanır + uyarı |

---

# 7) Prod ortamı (S4-FU-3)

Staging her merge'de kendiliğinden güncellenir; **prod sadece sürüm etiketiyle** (`v1.0.0`) ya da elle,
insan onayıyla çıkar. Her prod deploy'dan önce DB yedeği alınır.

| Uygulama | Dosya | Makine | Staging'den farkı |
|---|---|---|---|
| `mara-prod-api` | `prod/api.fly.toml` | app 2 × 512 MB (hiç uyumaz) + worker 2 × 1 GB | `APP_ENV=prod`, Sentry, `--no-server-header` |
| `mara-prod-web` | `prod/web.fly.toml` | 2 × 512 MB (hiç uyumaz) | `output: "standalone"` gerekir (Ezgi) |
| `mara-prod-db` | `prod/db.fly.toml` | 1 GB + 5 GB volume, 14 gün snapshot | sadece özel ağ |
| `mara-prod-redis` | `prod/redis.fly.toml` | 256 MB + 1 GB volume | sadece özel ağ, şifreli |
| Langfuse | staging'deki örnek | — | ayrı proje anahtarı (`mara-prod`) |
| Dosyalar | Tigris (Fly'ın S3'ü) | — | yüklemeler + export |

Tahmini maliyet ayda ~35–45 $ (makineler sürekli açık; fly.io/pricing). Uptime hedefi (NFR-19, %99/ay)
için API ve web en az 2 makineyle, `auto_stop_machines = "off"` çalışır.

## 7.1 Kurulum (bir kez)

```powershell
fly orgs create mara-prod
foreach ($a in "db","redis","api","web") { fly apps create "mara-prod-$a" --org mara-prod }

# Postgres (+ eklentiler)
fly volumes create pgdata -a mara-prod-db -r fra -s 5 --snapshot-retention 14 --yes
fly secrets set -a mara-prod-db POSTGRES_PASSWORD=<DB_SIFRE> --stage
fly deploy --config infra/fly/prod/db.fly.toml -a mara-prod-db
fly ssh console -a mara-prod-db -C "psql -U mara -d mara -c 'CREATE EXTENSION IF NOT EXISTS vector' -c 'CREATE EXTENSION IF NOT EXISTS pg_trgm'"

# Redis
fly volumes create redisdata -a mara-prod-redis -r fra -s 1 --yes
fly secrets set -a mara-prod-redis REDIS_PASSWORD=<REDIS_SIFRE> --stage
fly deploy --config infra/fly/prod/redis.fly.toml -a mara-prod-redis

# Dosya deposu (Tigris): çıktıdaki AWS_* değerlerini aşağıda S3_* olarak verin
fly storage create -a mara-prod-api -n mara-prod-files

# Langfuse'ta (staging örneği) yeni proje "mara-prod" açın, anahtarlarını alın.
# Sentry'de Python/FastAPI projesi açın, DSN'i alın (aşağıda §7.3).

fly secrets set -a mara-prod-api --stage `
  DATABASE_URL="postgresql+asyncpg://mara:<DB_SIFRE>@mara-prod-db.internal:5432/mara" `
  REDIS_URL="redis://:<REDIS_SIFRE>@mara-prod-redis.internal:6379/0" `
  S3_ENDPOINT_URL="https://fly.storage.tigris.dev" S3_ACCESS_KEY=<...> S3_SECRET_KEY=<...> `
  LANGFUSE_HOST="https://mara-staging-langfuse.fly.dev" LANGFUSE_PUBLIC_KEY=<pk-lf-prod-...> LANGFUSE_SECRET_KEY=<sk-lf-prod-...> `
  ANTHROPIC_API_KEY=<...> TAVILY_API_KEY=<...> `
  SENTRY_DSN=<https://...ingest.sentry.io/...> `
  CORS_ORIGINS="https://mara-prod-web.fly.dev" `
  JWT_SECRET=<staging'den FARKLI rastgele 48+ karakter>

fly scale count app=2 worker=2 -a mara-prod-api --yes    # ilk deploy'dan sonra
fly scale count 2 -a mara-prod-web --yes
```

> **Prod'da embedding:** Lokal/compose embedding'i makinedeki Ollama'dan alır (`OLLAMA_BASE_URL`). Prod'da
> Ollama yok; `FEATURE_MEMORY=false` (varsayılan) ile hafıza kapalı kalır. PDF yükleme indekslemesi
> embedding'e ihtiyaç duyar: v1.0'da prod'da PDF yükleme kapalı tutulmalı ya da bir embedding servisi
> (`OLLAMA_BASE_URL`) eklenmeli. Sürüm notlarında "bilinen sınırlılık" olarak geçer.

## 7.2 GitHub ayarları

| Tür | Ad | Değer |
|---|---|---|
| Secret | `FLY_PROD_API_TOKEN` | `fly tokens create org mara-prod --name github-prod --expiry 2160h` |
| Secret | `BACKUP_PASSPHRASE` | rastgele, uzun (yedekler AES256 ile şifrelenir; kasada saklayın) |
| Secret (ops.) | `SENTRY_AUTH_TOKEN` | Sentry → Settings → Auth Tokens (`project:releases`) |
| Secret (ops.) | `ALERT_WEBHOOK_URL` | Slack/Discord gelen webhook: uptime alarmı oraya da düşer |
| Variable | `UPTIME_ENABLED` | `true` (prod ayağa kalkınca; öncesinde uptime işi boşta kalır) |
| Variable (ops.) | `SENTRY_ORG`, `SENTRY_PROJECT` | Sentry sürüm kaydı için |
| Variable (ops.) | `FLY_PROD_API_APP`, `FLY_PROD_WEB_APP`, `FLY_PROD_DB_APP` | adlar farklıysa |
| Environment | `production` | **Required reviewers**: Furkan, Oğuz · Deployment branches/tags: `v*` |

## 7.3 Deploy ve geri alma

```bash
git tag -a v1.0.0 -m "v1.0.0" && git push origin v1.0.0     # S4-OG-3
```

`.github/workflows/deploy-prod.yml`: **DB yedeği → onay → API + worker (`alembic upgrade head`) → web →
duman testi → Sentry sürümü.** Duman testi kırılırsa API önceki imaja kendiliğinden döner.
Elle: Actions → *Deploy prod* → *Run workflow* → `ref`.

Elle geri alma:

```powershell
fly releases -a mara-prod-api --image
fly deploy -a mara-prod-api --config infra/fly/prod/api.fly.toml --image <önceki imaj>
```

Migration geri alınamazsa (veri dönüşümü) imajı geri almak yetmez: §7.4'teki deploy öncesi yedekten dönün.

## 7.4 Yedekleme ve geri yükleme

| Katman | Ne | Ne zaman | Saklama |
|---|---|---|---|
| Fly volume snapshot | diskin tamamı | günlük (Fly) | 14 gün |
| `db-backup.yml` | `pg_dump -Fc`, `pg_restore --list` ile doğrulanmış, AES256 şifreli | her gece 03:30 + her prod deploy öncesi | prod 30 gün, staging 7 gün (artifact) |

Elle yedek: Actions → *DB backup* → *Run workflow* (`prod` / `staging`).

Geri yükleme (artifact'ı indirip):

```bash
gpg --decrypt mara-prod.dump.gpg > mara.dump              # BACKUP_PASSPHRASE
fly proxy 15432:5432 -a mara-prod-db &                     # ayrı terminalde
fly scale count worker=0 -a mara-prod-api --yes            # yazanlar dursun
pg_restore --clean --if-exists --no-owner -h localhost -p 15432 -U mara -d mara mara.dump
fly scale count worker=2 -a mara-prod-api --yes
```

Snapshot'tan dönmek: `fly volumes snapshots list <vol-id>` → `fly volumes create pgdata --snapshot-id <id> -a mara-prod-db`
→ makineyi yeni volume ile yeniden oluşturun. **Geri yükleme provası:** ayda bir yedek staging DB'ye
yüklenip `/api/v1/health` ve geçmiş sayfası kontrol edilir.

## 7.5 İzleme ve alarm (NFR-19)

| Katman | Ne yakalar | Alarm |
|---|---|---|
| Sentry (`backend/app/telemetry/errors.py`) | API + worker'daki yakalanmamış hatalar, ERROR logları, arq iş hataları | Sentry alert kuralları (aşağıda) → e-posta |
| `uptime.yml` (30 dk) | `/api/v1/health` ve web ana sayfası 3 denemede 200 değil | `uptime-alarm` etiketli issue (+ webhook); düzelince kapanır, kesinti süresi yazılır |
| Harici izleyici (önerilir) | 5 dk aralıkla aynı iki adres | UptimeRobot / Better Stack ücretsiz planı, e-posta; aylık % uptime raporu NFR-19 kanıtı |
| Fly health check | `/api/v1/health` 15 sn | makineyi yeniden başlatır |
| Grafana / Prometheus | maliyet, süre, hata oranı (S3-FU-4) | lokal panel |

Sentry'de açılacak alert kuralları:
1. *Issues → Alerts → Create*: "A new issue is created" → e-posta (ekip).
2. "Number of events > 20 in 5 min" (hata patlaması) → e-posta + webhook.
3. Ortam filtresi `prod`; staging için ayrı, daha sessiz kural.

Sentry kişisel veri toplamaz: kullanıcı bilgisi, istek gövdesi, yerel değişkenler ve LLM girdi/çıktıları
kapalı; `Authorization`/`Cookie` başlıkları siliniyor. Örnekleme `SENTRY_TRACES_SAMPLE_RATE=0.05`.

## 7.6 v1.0 yayın kontrol listesi

- [ ] §7.1 kurulum, §7.2 GitHub ayarları
- [ ] `next.config.ts` → `output: "standalone"` (Ezgi) — yoksa web deploy atlanır
- [ ] S4-MU-1 auth main'de (prod URL'si herkese açık; auth yokken iş başlatma herkese açık olur)
- [ ] `v1.0.0` etiketi → *Deploy prod* yeşil, duman testi geçti
- [ ] Sentry'ye deneme hatası düştü (`fly ssh console -a mara-prod-api -C "python -c 'import logging; from app import telemetry; logging.getLogger(\"mara\").error(\"sentry deneme\")'"`)
- [ ] *DB backup* elle bir kez koştu, artifact indirildi, `pg_restore --list` açıldı
- [ ] `UPTIME_ENABLED=true`, harici izleyici kuruldu
- [ ] Final eval: `make eval n=5 judge=llm` → `make eval-final run=evals/reports/<koşu> spent=<$>` → `evals/reports/final-v1.0.md` sürüm notlarına bağlandı
- [ ] Demo videosu: canlı URL'de kayıt → referans araştırma → rapor → takip sorusu → PDF export
