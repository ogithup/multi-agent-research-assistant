# OWASP ASVS 4.0.3 · Seviye 1 kontrol listesi (NFR-10)

S4-FU-2 · hazırlayan: Furkan · birlikte doldurulacak: Muhammed (auth, API, KVKK).
Durum tarihi: 18.12.2026, `main` @ `3cd2866`. Her satır kodla kontrol edildi; kanıt sütunu dosyayı gösterir.

**Durum:** ✅ karşılanıyor · ⚠️ kısmen · ❌ yok · ⏳ açık PR/görev bekliyor · — uygulanamaz

Otomatik kontroller: `make security` ve `.github/workflows/security.yml` (haftalık + ilgili PR'lar):
bandit, pip-audit, pnpm audit, gitleaks, güvenlik birim testleri (SSRF, robots, yükleme, injection).

## Özet

| Bölüm | Sahibi |
|---|---|
| V1 Mimari | Oğuz |
| V2 Kimlik doğrulama, V3 Oturum | Muhammed (S4-MU-1), Ezgi (frontend) |
| V4 Erişim kontrolü, V8 Veri koruma, V13 API | Muhammed (S4-MU-1, S4-MU-3) |
| V5 Girdi doğrulama | Rumeysa (araçlar, Reader), Muhammed (şemalar) |
| V7 Loglama, V9 İletişim, V10 Bağımlılıklar, V14 Yapılandırma | Furkan |
| V12 Dosyalar | Muhammed, Rumeysa |

**v1.0 için kapatılması gerekenler** (kırmızılar, öncelik sırasıyla):
1. ~~V2/V3: auth 501~~ → S4-MU-1 ile kapandı (JWT + argon2id). **Kalan:** frontend istekleri token göndermiyor, bu yüzden staging/prod'da `AUTH_REQUIRED=false` (Ezgi'nin issue'su); açılınca tüm uçlar token ister.
2. ~~V13.2 / V11: rate limit yok~~ → S4-MU-1: IP başına 120/dk, giriş uçlarında 10/dk.
3. ~~V14.4: güvenlik başlıkları yok~~ → S4-MU-3: nosniff, DENY, no-referrer, CSP, HSTS (staging/prod).
4. ~~V8.3: `DELETE /me` yok~~ → S4-MU-3: hesap ve tüm verisi anında silinir.
5. V3.5: token'lar `localStorage`'da (frontend). Refresh token'ı HttpOnly çereze taşımak v1.1'e kaldı.

## V1 Mimari, tasarım, tehdit modeli

| # | Gereksinim | Durum | Kanıt / not |
|---|---|---|---|
| 1.1.x | Güvenlik gereksinimleri ve mimari belgeli | ✅ | Doküman 1 §11, `docs/architecture.md` |
| 1.4.1 | Erişim kontrolü güvenilir sunucu katmanında | ✅ | `backend/app/api/deps.py::get_current_user`, servisler `user_id` ile süzüyor |
| 1.5.x | Güvenilmeyen veri sınırları tanımlı (web içeriği = veri) | ✅ | Reader `<document>` sarmalama: `backend/app/agents/reader/guard.py` (S4-RU-2) |
| 1.14.x | Bileşenler ayrık, en az yetki | ✅ | Reader araç yetkisi kısıtlı; prod imajları root değil (backend `USER app` uid 10001, frontend `USER node`) |

## V2 Kimlik doğrulama (FR-18)

| # | Gereksinim | Durum | Kanıt / not |
|---|---|---|---|
| 2.1.1 | Şifre ≥ 12 karakter (ASVS) | ⚠️ | Backend 12–128 karakter zorunlu (S4-MU-3, `schemas/auth.py`). Frontend kayıtta `minLength=6`: 12'ye çekilmeli (Ezgi); kısa şifre şimdilik 422 alır |
| 2.1.7 | Sızmış şifre kontrolü | ❌ | v1.0'da yok (dış servise bağımlılık istemedik); v1.1: k-anon HIBP |
| 2.2.1 | Brute force koruması (rate limit / kilit) | ✅ | Giriş uçlarında IP başına 10/dk (`core/ratelimit.py::auth_rate_limit`, S4-MU-1); hesap kilidi yok |
| 2.4.1 | Şifreler güçlü tek yönlü hash ile | ✅ | argon2id (`core/security.py`), parametre değişince girişte yeniden hash |
| 2.5.x | Kimlik bilgisi kurtarma güvenli | — | v1.0 kapsamında şifre sıfırlama yok |
| 2.10.x | Servis hesapları / gömülü şifre yok | ⚠️ | Kodda sabit şifre yok (gitleaks). Geliştirici kullanıcısı şifresiz, giriş yapamaz; sadece `AUTH_REQUIRED` kapalıyken tokensız isteklerde kullanılır |

## V3 Oturum yönetimi

| # | Gereksinim | Durum | Kanıt / not |
|---|---|---|---|
| 3.2.x | Oturum anahtarı girişte üretilir, yeterli entropi | ✅ | HS256 JWT, `jti` rastgele; `JWT_SECRET` staging/prod'da ≥ 32 karakter zorunlu (yoksa API açılmaz) |
| 3.3.1 | Çıkışta oturum sonlanır | ⚠️ | Frontend çıkışta token'ları siliyor (`lib/auth.ts::clearAuthSession`, E2E ile doğrulandı). Sunucu tarafı refresh iptali S4-MU-1 |
| 3.3.2 | Oturum süresi sınırlı | ✅ | Access 15 dk, refresh 7 gün (`ACCESS_TOKEN_MINUTES`, `REFRESH_TOKEN_DAYS`) |
| 3.5.x | Token'lar güvenli saklanır | ❌ | Access ve refresh token `localStorage`'da: XSS'te çalınabilir. Öneri: refresh token'ı `HttpOnly; Secure; SameSite=Strict` çerez |

## V4 Erişim kontrolü

| # | Gereksinim | Durum | Kanıt / not |
|---|---|---|---|
| 4.1.1 | Erişim kuralları sunucuda uygulanır | ✅ | Tüm rapor/iş sorguları `ResearchJob.user_id == user.id`: `services/report_service.py` |
| 4.2.1 | IDOR: başkasının kaydına erişilemez | ⚠️ | Sorgular `user_id` ile süzülüyor, kayıt yoksa 404. İki kullanıcılı test auth gelince eklenmeli (şu an herkes geliştirici kullanıcısı) |
| 4.3.1 | Yönetim arayüzleri korumalı | ✅ | `/docs` ve `/openapi.json` prod'da kapalı (S4-MU-3); Grafana sadece lokalde (anonim Viewer) |

## V5 Girdi doğrulama, temizleme, kodlama

| # | Gereksinim | Durum | Kanıt / not |
|---|---|---|---|
| 5.1.3 | Tüm girdiler şemaya karşı doğrulanır | ✅ | Pydantic şemaları; `ResearchCreate.question` uzunluk sınırlı (`schemas/research.py`) |
| 5.1.5 | Yönlendirme/URL'ler izin listesiyle | ✅ | Kaynak linkleri yalnızca http(s): `app/reports/[id]/page.tsx::safeHref` |
| 5.2.1 | Güvenilmeyen HTML temizlenir | ✅ | `react-markdown` ham HTML'i işlemez (`rehype-raw` yok), `dangerouslySetInnerHTML` yok |
| 5.2.6 | SSRF koruması | ✅ | `tools/fetch.py`: sadece http/https, özel/loopback/link-local IP engeli, yönlendirmede yeniden kontrol, 10 MB / 15 sn (NFR-12). Testler: `tools/tests/test_fetch.py` |
| 5.3.4 | SQL injection: parametreli sorgu | ✅ | SQLAlchemy ORM; ham SQL birleştirme yok (bandit B608 temiz) |
| 5.3.x | Prompt injection (LLM'e özgü, NFR-11) | ✅ | Okunan içerik `<document>` içinde veri; Reader arama yapamaz. Testler: `agents/reader/tests/test_guard.py` |
| 5.5.2 | XML dış varlık (XXE) | ⚠️ | `tools/arxiv.py` stdlib ElementTree; DOCTYPE/ENTITY içeren cevap reddediliyor (XXE ve billion-laughs kapalı). bandit B314 baseline'da kabul; `defusedxml` daha temiz çözüm |
| 5.1.x | robots.txt ve oran sınırı (NFR-20) | ✅ | `tools/crawl_policy.py` (S4-RU-1), testler `test_crawl_policy.py` |

## V7 Hata yönetimi ve loglama

| # | Gereksinim | Durum | Kanıt / not |
|---|---|---|---|
| 7.1.1 | Loglarda şifre/token yok | ✅ | structlog JSON; istek gövdesi loglanmıyor. Sentry `send_default_pii=False` (S4-FU-3) |
| 7.1.x | Olaylar request/job/trace id ile izlenebilir | ✅ | `core/logging.py` `X-Request-ID`; Langfuse trace (NFR-14) |
| 7.4.1 | Beklenmeyen hatada genel mesaj, iç detay yok | ✅ | `core/errors.py::_unhandled_error_handler` → 500 + `request_id` |
| 7.x | Merkezi hata takibi ve alarm | ⚠️ | Sentry (S4-FU-3) ve uptime alarmı eklendi; frontend Sentry'si yok |

## V8 Veri koruma

| # | Gereksinim | Durum | Kanıt / not |
|---|---|---|---|
| 8.2.1 | Hassas veri önbelleğe alınmaz | ✅ | API JSON cevapları; SSE `cache-control: no-cache` |
| 8.3.1 | Hassas veri URL'de gönderilmez | ✅ | Token'lar header'da; SSE yalnızca `last_event_id` taşır |
| 8.3.2 | Kullanıcı verisini silebilir (KVKK, NFR-13) | ✅ | `DELETE /me` (S4-MU-3): işler, raporlar, kanıtlar, yüklemeler, LangGraph checkpoint'leri ve MinIO dosyaları anında silinir; gerçek Postgres testi `tests/integration/test_account_deletion.py`. Langfuse/Sentry kayıtları kendi saklama süreleriyle silinir |
| 8.3.x | Yedekler korumalı | ⏳ | Günlük şifreli olmayan `pg_dump` artifact'ı (S4-FU-3, 14 gün). Repo private olmalı; S3'e taşınırsa sunucu tarafı şifreleme |

## V9 İletişim

| # | Gereksinim | Durum | Kanıt / not |
|---|---|---|---|
| 9.1.1 | Tüm trafik TLS | ✅ | `infra/fly/*.fly.toml` `force_https = true` |
| 9.2.x | İç servisler özel ağda | ✅ | Postgres/Redis Fly özel ağı (`.internal`), dışa port yok |

## V10 Zararlı kod

| # | Gereksinim | Durum | Kanıt / not |
|---|---|---|---|
| 10.3.2 | Bağımlılıklar sabit ve taranıyor | ✅ | `uv.lock`, `pnpm-lock.yaml`; Dependabot; pip-audit + pnpm audit (haftalık) |
| 10.x | Repoda gizli bilgi yok | ✅ | gitleaks pre-commit + CI tüm geçmiş |
| 10.x | Statik analiz | ✅ | bandit (orta+), ruff `S` kuralları, mypy strict |

## V12 Dosyalar ve kaynaklar

| # | Gereksinim | Durum | Kanıt / not |
|---|---|---|---|
| 12.1.1 | Büyük dosya reddi | ✅ | `services/upload_service.py` boyut sınırı |
| 12.2.1 | Dosya türü içerikten doğrulanır | ✅ | MIME + `%PDF-` magic byte (`upload_service.py`, `tools/pdf.py`) |
| 12.3.x | Dosya adı yol olarak kullanılmaz | ✅ | Nesne anahtarı sunucuda üretiliyor (MinIO/S3) |
| 12.5.x | Yüklemeler web kökünden sunulmaz | ✅ | MinIO bucket, doğrudan URL yok |

## V13 API ve web servisleri

| # | Gereksinim | Durum | Kanıt / not |
|---|---|---|---|
| 13.1.x | CORS izin listesi | ✅ | `CORS_ORIGINS`; staging/prod'da `*` reddedilir. Metot/başlık listesi dar, credentials kapalı (token başlıkta) |
| 13.2.1 | İzin verilmeyen HTTP metotları reddedilir | ✅ | FastAPI rota bazlı (405) |
| 13.2.x | Kimlik doğrulama tüm uçlarda | ⚠️ | Backend hazır (`AUTH_REQUIRED`); frontend token gönderene kadar staging/prod'da kapalı |
| 13.x | Oran sınırı ve kota | ✅ | Günlük iş + $ kotası (FR-18) ve IP başına istek sınırı (S4-MU-1) |
| 13.x | Güvenlik başlıkları | ✅ | `core/headers.py` (S4-MU-3): nosniff, `X-Frame-Options: DENY`, `Referrer-Policy: no-referrer`, CSP `default-src 'none'`, HSTS (staging/prod), auth ve `/me`'de `Cache-Control: no-store` |

## V14 Yapılandırma

| # | Gereksinim | Durum | Kanıt / not |
|---|---|---|---|
| 14.1.x | Tekrarlanabilir, otomatik build/deploy | ✅ | `deploy.yml` (staging), `deploy-prod.yml` (S4-FU-3) |
| 14.2.x | Bağımlılık güncelliği | ✅ | Dependabot (pip, npm, docker, actions) |
| 14.3.2 | Prod'da debug kapalı | ✅ | `DEBUG=False` varsayılan; prod `APP_ENV=prod` |
| 14.3.3 | Sürüm bilgisi sızmaz | ⚠️ | `/api/v1/health` sürüm döner (izleme için bilinçli). `server` başlığı uvicorn: `--no-server-header` önerilir |
| 14.4.x | Güvenlik başlıkları | ✅ | V13 ile aynı (S4-MU-3) |
| 14.5.x | Gizli bilgiler ortam değişkeni/secret | ✅ | `.env` repoda yok; Fly secrets, GitHub Actions secrets |
| 14.x | Konteyner sertleştirme | ✅ | Prod imajları root değil: `infra/docker/backend.Dockerfile` (`USER app`), `frontend.Dockerfile` (`USER node`) |

## Kabul edilen bulgular

| Araç | Bulgu | Yer | Gerekçe | Gözden geçirme |
|---|---|---|---|---|
| bandit | B314 (ElementTree.fromstring) | `backend/app/tools/arxiv.py:37` | arXiv cevabı DOCTYPE/ENTITY içeriyorsa parse edilmeden reddediliyor; XXE ve entity genişlemesi mümkün değil. `infra/security/bandit-baseline.json` | `defusedxml`'e geçince baseline'dan silinir |
| pip-audit | orjson 3.13.0: PYSEC-2026-4403…4406 | dolaylı (langgraph-sdk, langgraph-checkpoint-postgres, langsmith) | 18.12.2026 itibarıyla düzeltilmiş sürüm yok. Uygulama orjson'ı doğrudan kullanmıyor; LangGraph checkpoint serileştirmesi kendi state'imiz (saldırgan kontrolünde değil). Haftalık koşu düzeltme çıkınca kırmızıya döner | Düzeltme yayımlanınca `uv lock --upgrade-package orjson` |

## Nasıl güncellenir?

Bir maddeyi kapatan PR bu dosyadaki satırı ✅ yapar ve kanıtı (dosya/test) yazar. Kırmızı madde kalırsa
v1.0 sürüm notlarının "Bilinen sınırlılıklar" bölümüne taşınır (S4-OG-3).
