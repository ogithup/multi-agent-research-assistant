# Final eval raporu (v1.0) — 20261219

- Koşu: `20261219T162255Z-api` · commit `3c35822`
- Soru: 5 (`evals/datasets/sprint1_draft.json`) · derinlik `quick` · profil `haiku` · iş başına bütçe 0.150 $
- Yargıç `llm` · link kontrolü açık

## Kalite kapısı (doküman §12)

| Metrik | Değer | Hedef | Durum |
|---|---|---|---|
| Atıf doğruluğu (citation precision) | %78.6 | >= 0.9 | ❌ |
| Uydurma kaynak oranı | %0.0 | <= 0 | ✅ |
| Sadakat (1–5) | 4.26 | >= 4 | ✅ |
| Süre p50 | 85.2 sn | <= 180 | ✅ |
| İş başına ortalama maliyet | 0.036 $ | <= 0.6 | ✅ |
| Başarı oranı | %100.0 | >= 0.95 | ✅ |
| Atıf bütünlüğü | %100.0 | >= 0.9 | ✅ |
| Atıfsız sayı oranı | %65.2 | <= 0.1 | ❌ |

## Harcama

- Eval'in ölçtüğü: araştırma 0.181 $ + yargıç 0.187 $
- Bu koşunun toplamı: 0,37 $ (ön koşu dahil gün toplamı 0,61 $)
- Süre p95: 143 sn · citation recall %45.4 · link geçerliliği %100.0 (13 link)

## Not

v1.0 final eval (S4-FU-3): sprint1_draft setinden ilk 5 soru, quick derinlik, haiku, gerçek web araması (Tavily) + arXiv/Semantic Scholar. Kalan kapılar: citation_precision (0,79) ve uncited_numeric_ratio (0,65); yazar rapordaki sayıların çoğunu atıfsız bırakıyor, atıflı iddiaların bir kısmı da kaynakça tam desteklenmiyor.

## Soru bazında

| id | durum | süre (s) | $ | kaynak | bütünlük | recall | precision | sadakat | link ok | uydurma |
|---|---|---|---|---|---|---|---|---|---|---|
| eval_01 | completed | 142.69 | 0.0452 | 3 | 1 | 0.5 | 1 | 4.733 | 1 | 0 |
| eval_02 | completed | 97.41 | 0.0345 | 3 | 1 | 0.4286 | 0.6842 | 4.5 | 1 | 0 |
| eval_03 | completed | 85.16 | 0.0359 | 2 | 1 | 0.4483 | 0.7692 | 3.923 | 1 | 0 |
| eval_04 | completed | 76.75 | 0.0217 | 2 | 1 | 0.3913 | 0.7778 | 4.222 | 1 | 0 |
| eval_05 | completed | 84.78 | 0.0435 | 3 | 1 | 0.5 | 0.7143 | 3.929 | 1 | 0 |
