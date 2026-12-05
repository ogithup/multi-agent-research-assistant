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
  CORS_ORIGINS="https://mara-staging-web.fly.dev"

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
