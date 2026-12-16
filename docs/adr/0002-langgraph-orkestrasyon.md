# 0002 — Orkestrasyon LangGraph ile

Durum: kabul edildi (Sprint 2–3)

## Bağlam
Paralel arama, koşullu Critic döngüsü, plan onayı için duraklama ve çökme sonrası devam gerekiyor.

## Karar
Tek bir `StateGraph`: `Send` ile fan-out, koşullu kenarlarla Critic döngüsü, `interrupt` ile
plan onayı, `AsyncPostgresSaver` ile checkpoint. Checkpoint tablolarını Alembic değil LangGraph yönetir.

## Sonuç
Devam ve duraklama hazır geliyor. Checkpoint yalnızca `contracts.py` tiplerini geri yükler;
yeni bir tip oraya eklenmelidir.
