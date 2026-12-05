# syntax=docker/dockerfile:1.7
# Backend (api + worker aynı imaj). Build context: repo kökü.
FROM python:3.12-slim AS base
COPY --from=ghcr.io/astral-sh/uv:0.5 /uv /uvx /usr/local/bin/
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PROJECT_ENVIRONMENT=/opt/venv \
    PATH="/opt/venv/bin:$PATH"
WORKDIR /srv/backend

# Önce sadece bağımlılıklar: kod değişince bu katman cache'ten gelir.
FROM base AS deps
COPY backend/pyproject.toml backend/uv.lock ./
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-install-project --no-dev

# Geliştirme: dev bağımlılıkları da var, kod volume ile bağlanır (--reload).
FROM deps AS dev
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-install-project
COPY backend/ ./
EXPOSE 8000

# Prod: sadece runtime bağımlılıkları, root olmayan kullanıcı.
FROM deps AS prod
COPY backend/ ./
# Fly.io staging (S2-FU-3): release (alembic) ve worker giriş betikleri
COPY --chmod=0755 infra/fly/bin/ /usr/local/bin/
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev \
 && useradd --create-home --uid 10001 app
USER app
EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers"]
