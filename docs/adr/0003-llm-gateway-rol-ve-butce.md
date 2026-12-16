# 0003 — LLM gateway: rol bazlı model ve iş bütçesi

Durum: kabul edildi (Sprint 1, Sprint 3'te bütçe)

## Bağlam
Ajanlar sağlayıcıya bağlı olmamalı; her işin maliyeti sınırlı olmalı (NFR-09).

## Karar
- Ajanlar model değil rol adı verir; eşleme `llm/models.yaml`'da, çağrılar LiteLLM üzerinden.
- İş başına bir gateway: maliyet defteri, retry, yedek model, bütçe.
- `LLM_PROFILE=haiku` ucuz deneme profili, `LLM_MAX_BUDGET_USD` makine genelinde üst sınır.

## Sonuç
Model değiştirmek ayar değişikliği. Fiyatlar `llm/pricing.py`'de elle tutulur.
