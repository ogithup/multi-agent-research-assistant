# 0004 — Canlı ortam yok, yerelde çalışma

Durum: kabul edildi (5 Aralık 2026)

## Bağlam
Ödeme kartı veya kapasite riski olmayan, ücretsiz ve güvenilir bir barındırma bulunamadı.

## Karar
Demo ve v1.0 `docker compose` ile yerelde çalışır.

## Sonuç
- Plandaki "canlı URL" hedefi ve NFR-19 (%99 uptime) **karşılanmaz**.
- `infra/fly/` ve `deploy.yml` repoda durur; `FLY_API_TOKEN` olmadığı için deploy yapmaz.
