# E2E testleri (S4-FU-1 · sahibi: Furkan)

Playwright ile kullanıcının gözünden uçtan uca akış:
**giriş → araştırma → canlı izleme → rapor → takip sorusu → export.**

## Çalıştırma

```bash
make e2e          # sahte API ile (CI'ın koştuğu): Docker ve anahtar gerekmez
make e2e-stack    # çalışan yığına karşı: önce `make up`, .env'de USE_FAKE_RUNNER=true
```

Elle:

```bash
cd e2e
pnpm install
pnpm exec playwright install chromium   # ya da kurulu Edge/Chrome: E2E_CHANNEL=msedge
pnpm exec playwright test               # mocked
pnpm exec playwright test --ui          # adım adım izleyerek
pnpm exec playwright show-report        # son koşunun HTML raporu
```

## İki mod

| Mod | Ne koşar | Ne zaman |
|---|---|---|
| `mocked` (varsayılan) | Frontend'in prod build'i (`next build && next start`, port 3100). API'ye giden her isteği Playwright yakalar ve `fixtures/mock-api.ts` OpenAPI şemalarına uyan cevap döner (SSE akışı dahil). | Her PR (CI `e2e` işi), lokal |
| `stack` (`E2E_MODE=stack`) | `make up` ile ayağa kalkan gerçek API + arq worker + Postgres + Redis + web. LLM yerine `USE_FAKE_RUNNER=true` sahte koşucusu. | Demo öncesi, lokal |

Mocked modda frontend `NEXT_PUBLIC_API_BASE_URL=http://127.0.0.1:8999` ile derlenir; o adreste hiçbir
süreç dinlemez, tüm istekler testte yakalanır. Mock'ta karşılığı olmayan bir istek 404 alır ve test
raporuna `unhandled-api-calls` eki olarak düşer: yeni bir uç eklendiyse mock'a da eklenmeli.

## Senaryolar

| Dosya | Senaryo |
|---|---|
| `tests/mocked/research-journey.spec.ts` | Ana yolculuk: giriş, araştırma başlatma (soru + derinlik), canlı izleme (plan, kaynaklar, akan rapor, maliyet), rapor, atıf paneli (FR-12), "Nasıl üretildi?" (FR-20), takip sorusu (FR-14), geçmiş (FR-17) |
| `tests/mocked/auth.spec.ts` | Giriş, token yenileme, çıkış; yanlış şifre; kayıt (FR-18) |
| `tests/mocked/export.spec.ts` | Markdown + PDF indirme, token'lı istek; export ucu yanıt vermezse yerel Markdown (FR-13) |
| `tests/mocked/failure-states.spec.ts` | Kuyruğa eklenemeyen iş, iş sürerken iptal (FR-16), hata veren iş, yanıtlanamayan takip sorusu |
| `tests/stack/stack-journey.spec.ts` | Aynı yolculuk gerçek API + worker + SSE ile |

### Henüz bağlı olmayan parçalar

- **Export:** `ExportButtons` (S4-EZ-2) main'de ama rapor sayfasına bağlı değil; backend ucu S4-MU-2'de.
  Butonlar sayfada yokken `export.spec.ts` testleri **fixme** (atlandı) görünür, butonlar bağlandığı gün
  kendiliğinden koşar. Butonlar geçici olarak bağlanarak denendi: iki test de geçiyor.
- **Auth backend:** `/auth/*` uçları S4-MU-1'e kadar 501 döner. Mocked mod sözleşmeye göre test eder;
  stack modda giriş adımı 501 görünce atlanır.

## Ortam değişkenleri

| Değişken | Varsayılan | Açıklama |
|---|---|---|
| `E2E_MODE` | `mocked` | `stack`: gerçek yığın |
| `E2E_BASE_URL` | `http://localhost:3000` | stack modda web adresi |
| `E2E_API_URL` | `http://localhost:8000` | stack modda API (sağlık + auth/export yoklaması) |
| `E2E_WEB_PORT` | `3100` | mocked modda frontend portu |
| `E2E_WEB_COMMAND` | build + start | mocked modda frontend komutu (örn. hızlı deneme için `pnpm --dir ../frontend dev --port 3100`) |
| `E2E_CHANNEL` | — | `msedge` / `chrome`: Playwright Chromium'u indirmeden kurulu tarayıcı |
| `PNPM` | `pnpm` | pnpm komutu (örn. `corepack pnpm`) |

Lokalde `reuseExistingServer` açık: 3100'de zaten bir frontend çalışıyorsa onu kullanır. O sunucu
farklı bir API adresiyle derlendiyse testler yanlış adrese gider; kapatıp tekrar koşun.
