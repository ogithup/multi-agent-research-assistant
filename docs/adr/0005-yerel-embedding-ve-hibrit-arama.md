# 0005 — Yerel embedding (BGE-M3) ve hibrit arama

Durum: kabul edildi (Sprint 3)

## Bağlam
RAG ve uzun dönem hafıza embedding istiyor; ek API anahtarı ve maliyet istenmiyor.

## Karar
Makinedeki Ollama'da `bge-m3` (1024 boyut); PostgreSQL'de pgvector ve full-text birlikte.

## Sonuç
Embedding ücretsiz, ama Ollama'nın makinede çalışıyor olması gerekir.
