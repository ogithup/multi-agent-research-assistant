-- İlk açılışta bir kez çalışır (pgdata volume boşsa).
-- Uygulama DB'si: pgvector eklentisi (chunks.embedding, reports.embedding)
CREATE EXTENSION IF NOT EXISTS vector;
CREATE EXTENSION IF NOT EXISTS pg_trgm;   -- başlıkta arama (FR-17)

-- Langfuse kendi şemasını ayrı DB'de tutar.
CREATE DATABASE langfuse;
