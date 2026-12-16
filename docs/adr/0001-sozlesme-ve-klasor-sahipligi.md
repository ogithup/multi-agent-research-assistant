# 0001 — Sözleşme önce, klasör sahipliği, registry

Durum: kabul edildi (Sprint 1)

## Bağlam
6 kişi aynı repoda 4 hafta, birbirine bağımlı modüller geliştiriyor.

## Karar
- Her klasörün tek sahibi vardır (`.github/CODEOWNERS`).
- `state.py`, `contracts.py`, `agents/base.py` ve OpenAPI önce donar; değişiklik ayrı PR ister.
- Ajanlar `@register_agent`, araçlar `@register_tool` ile kendini kaydeder; graph ajanları
  import etmez.
- Testler FakeLLM ve fixture'larla, ağsız çalışır.

## Sonuç
Paralel çalışma mümkün oldu. Başka klasördeki değişiklik sahibin onayını bekler.
