# Final eval raporu (v1.0) — 20261219

- Koşu: `20261219T195031Z-api` · commit `f2128a9`
- Soru: 5 (`evals/datasets/sprint1_draft.json`) · derinlik `quick` · profil `haiku` · iş başına bütçe 0.150 $
- Yargıç `llm` · link kontrolü açık

## Kalite kapısı (doküman §12)

| Metrik | Değer | Hedef | Durum |
|---|---|---|---|
| Atıf doğruluğu (citation precision) | %83.1 | >= 0.9 | ❌ |
| Uydurma kaynak oranı | %0.0 | <= 0 | ✅ |
| Sadakat (1–5) | 4.42 | >= 4 | ✅ |
| Süre p50 | 106 sn | <= 180 | ✅ |
| İş başına ortalama maliyet | 0.041 $ | <= 0.6 | ✅ |
| Başarı oranı | %100.0 | >= 0.95 | ✅ |
| Atıf bütünlüğü | %100.0 | >= 0.9 | ✅ |
| Atıfsız sayı oranı | %8.6 | <= 0.1 | ✅ |

## Harcama

- Eval'in ölçtüğü: araştırma 0.204 $ + yargıç 0.201 $
- Bu koşunun toplamı: 0,41 $ (gün toplamı, ön koşular dahil: 1,02 $)
- Süre p95: 168 sn · citation recall %55.7 · link geçerliliği %100.0 (9 link)

## Not

v1.0 final eval (S4-FU-3): sprint1_draft setinden ilk 5 soru, quick derinlik, haiku, gerçek web araması (Tavily) + arXiv/Semantic Scholar. Kod: main (#152 rapor dili/injection, #153 prompt iyileştirmeleri) + #155 (atıfsız sayı ölçümü yalnız iddia bölümlerinde). Önceki koşu (20261219T162255Z): 8 kapının 6'sı; bu koşu 7'si. Kalan kapı: citation_precision 0,83 (hedef 0,90).

## Soru bazında

| id | durum | süre (s) | $ | kaynak | bütünlük | recall | precision | sadakat | link ok | uydurma |
|---|---|---|---|---|---|---|---|---|---|---|
| eval_01 | completed | 168.39 | 0.0463 | 2 | 1 | 0.5806 | 0.8333 | 4.333 | 1 | 0 |
| eval_02 | completed | 105.61 | 0.0383 | 2 | 1 | 0.5161 | 1 | 4.875 | 1 | 0 |
| eval_03 | completed | 90.66 | 0.0402 | 2 | 1 | 0.5926 | 0.7647 | 4.25 | 1 | 0 |
| eval_04 | completed | 97.16 | 0.035 | 1 | 1 | 0.52 | 0.7692 | 4.462 | 1 | 0 |
| eval_05 | completed | 119.49 | 0.0445 | 2 | 1 | 0.5769 | 0.75 | 4.2 | 1 | 0 |
