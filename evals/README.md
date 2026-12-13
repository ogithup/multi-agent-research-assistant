# Eval (sahibi: Furkan)

Raporların kalitesini, süresini ve maliyetini ölçer. Günlük geliştirmede **anahtarsız** çalışır.

| Komut | Ne yapar | Para |
|---|---|---|
| `make eval-smoke` | Sahte hedefle koşucunun ve metriklerin kendisini dener | 0 $ |
| `make eval n=3` | Çalışan API'ye (`make up`) 3 soru, derinlik `quick` | API sahte moddaysa 0 $ |
| `make eval n=3 judge=llm` | Sadakati LLM yargıçla ölçer | + en fazla `EVAL_JUDGE_BUDGET_USD` |
| `make eval-dashboard` | `evals/reports/dashboard.html`: koşuların kalite/maliyet paneli | 0 $ |
| `make eval-baseline run=evals/reports/<koşu> spent=0.42` | Baseline raporu (`baseline-<tarih>.md`, repoya girer) | 0 $ |
| `make monitoring` | Grafana (http://localhost:3002) + Prometheus: canlı maliyet/süre/hata | 0 $ |

## Gerçek deneme (anahtarla)

1. Önce sahte modda geçtiğinden emin olun: `.env`'de `USE_FAKE_RUNNER=true`, `make up`, `make eval n=1`.
2. `.env`: `USE_FAKE_RUNNER=false`, `LLM_PROFILE=haiku`, `LLM_MAX_BUDGET_USD=0.25`, anahtarlar.
3. `make up` (worker'ın yeni ayarı okuması için yeniden başlatın), sonra `make eval n=1`.
   Koşucu en kötü durumdaki harcamayı yazar ve onay ister.
4. Sonuç `evals/reports/<zaman>-api/summary.md`. Harcamayı Console'dan (anahtar bazında) kontrol edin.

İş başına bütçe `.env`'deki `LLM_MAX_BUDGET_USD`'den gelir (`--budget` ile ezilir). Sunucu da aynı
değerle her işi sınırlar, yani istek daha fazlasını istese bile aşılmaz.

## Metrikler (`evals/metrics/`)

| Metrik | Nasıl | Kapı |
|---|---|---|
| `citation_precision` | Her (iddia, [n]) çifti: kaynak n'nin metni iddiayı destekliyor mu (yargıç ≥ 4/5) | ≥ 0,90 |
| `faithfulness_avg` | Atıflı iddia başına en iyi yargıç puanı, 1–5 | ≥ 4 |
| `fabricated_rate` | Açılmayan kaynak (404/410, olmayan alan adı) / kontrol edilen | 0 |
| `link_validity` | 2xx dönen kaynak oranı (403/429 "bot engeli" uydurma sayılmaz) | — |
| `citation_recall_avg` | Atıflı iddia oranı | — |
| `citation_integrity_avg`, `uncited_numeric_ratio_avg` | Yapısal (S1) | ≥ 0,90 · ≤ 0,10 |
| `duration_p50_s`, `cost_avg_usd`, `success_rate` | Koşudan | ≤ 180 sn · ≤ 0,60 $ · ≥ 0,95 |

Yargıç: `lexical` (ücretsiz, kelime/sayı örtüşmesi, **yaklaşık**) ya da `llm` (LLM-as-judge, `critic`
rolünün modeli; `EVAL_JUDGE_MODEL` ile değişir). Kaynağın metni linkten okunur; sayfa açılmazsa çift
"doğrulanamadı" sayılır ve `verifiable_ratio`'da görünür.

## Otomatik eval (`.github/workflows/eval.yml`)

Gece çalışmaz. Elle (Actions → Eval → Run workflow) ya da `agents/**/prompts` veya `llm/models.yaml`
değişen PR'larda 3 soruyla koşar ve sonucu PR'a yorum olarak yazar. `ANTHROPIC_API_KEY` ve
`TAVILY_API_KEY` repo secret'ları yoksa harcama yapmadan atlanır. `skip-eval` etiketi PR'da atlatır.
