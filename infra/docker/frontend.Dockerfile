# syntax=docker/dockerfile:1.7
# Frontend (Next.js 15). Build context: repo kökü.
FROM node:22-alpine AS base
RUN corepack enable
WORKDIR /srv/frontend

FROM base AS deps
COPY frontend/package.json frontend/pnpm-lock.yaml frontend/pnpm-workspace.yaml ./
RUN --mount=type=cache,target=/root/.local/share/pnpm/store \
    pnpm install --frozen-lockfile

# Geliştirme: kaynak volume ile bağlanır.
FROM deps AS dev
COPY frontend/ ./
EXPOSE 3000
CMD ["pnpm", "dev", "--hostname", "0.0.0.0", "--port", "3000"]

FROM deps AS build
COPY frontend/ ./
ARG NEXT_PUBLIC_API_BASE_URL
ENV NEXT_PUBLIC_API_BASE_URL=$NEXT_PUBLIC_API_BASE_URL
RUN pnpm build

# Prod: next.config'de `output: "standalone"` gerekir (Ezgi).
FROM node:22-alpine AS prod
WORKDIR /srv/frontend
ENV NODE_ENV=production
COPY --from=build /srv/frontend/.next/standalone ./
COPY --from=build /srv/frontend/.next/static ./.next/static
COPY --from=build /srv/frontend/public ./public
USER node
EXPOSE 3000
CMD ["node", "server.js"]
