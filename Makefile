# Multi-Agent Research Assistant — geliştirici komutları (sahibi: Furkan)
# Windows: WSL2 veya Git Bash içinden çalıştırın.
SHELL := /bin/bash
.DEFAULT_GOAL := help

COMPOSE   := docker compose -f infra/compose.yaml --env-file $(if $(wildcard .env),.env,.env.example)
BACKEND   := cd backend &&
FRONTEND  := cd frontend &&
OPENAPI   := docs/api/openapi.json
API_TYPES := frontend/lib/api/schema.d.ts

.PHONY: help env up up-worker down nuke logs ps sh-api migrate migration \
        install lint fmt typecheck test test-integration seed-cassettes record-cassettes cov gen-api check-api \
        eval eval-smoke eval-dashboard eval-baseline monitoring precommit ci

help: ## Komutları listele
	@grep -E '^[a-zA-Z_-]+:.*?## ' $(MAKEFILE_LIST) | awk 'BEGIN{FS=":.*?## "}{printf "  \033[36m%-18s\033[0m %s\n",$$1,$$2}'

env: ## .env yoksa .env.example'dan oluştur
	@test -f .env || (cp .env.example .env && echo ".env oluşturuldu — API anahtarlarını doldurun")

# ---------- Ortam ----------
up: env ## Tüm servisleri başlat (postgres, redis, minio, api, web, langfuse)
	$(COMPOSE) up -d --build
	@echo "API: http://localhost:8000/docs  |  Web: http://localhost:3000  |  Langfuse: http://localhost:3001  |  MinIO: http://localhost:9001"

up-worker: env ## ARQ worker dahil başlat (Sprint 2+)
	$(COMPOSE) --profile worker up -d --build

monitoring: env ## Maliyet/kalite paneli: Prometheus + Grafana (http://localhost:3002)
	$(COMPOSE) --profile monitoring up -d
	@echo "Grafana: http://localhost:3002  (MARA — maliyet ve kalite)  |  Prometheus: http://localhost:9090"

down: ## Servisleri durdur (veri korunur)
	$(COMPOSE) --profile worker --profile monitoring down

nuke: ## Servisleri ve TÜM volume'ları sil (DB sıfırlanır)
	$(COMPOSE) --profile worker --profile monitoring down -v --remove-orphans

logs: ## Logları izle (örn: make logs s=api)
	$(COMPOSE) logs -f --tail=200 $(s)

ps: ## Servis durumları
	$(COMPOSE) ps

sh-api: ## api konteynerinde shell
	$(COMPOSE) exec api bash

migrate: ## Alembic migration'larını uygula
	$(COMPOSE) exec api alembic upgrade head

migration: ## Yeni migration (sadece Muhammed): make migration m="add chunks"
	$(COMPOSE) exec api alembic revision --autogenerate -m "$(m)"

# ---------- Kalite ----------
install: ## Lokal bağımlılıklar (uv + pnpm) ve pre-commit hook'ları
	$(BACKEND) uv sync
	@if [ -f frontend/package.json ]; then $(FRONTEND) pnpm install; fi
	uv tool run pre-commit install

lint: ## ruff + eslint
	$(BACKEND) uv run ruff check . && uv run ruff format --check .
	@if [ -f frontend/package.json ]; then $(FRONTEND) pnpm lint; fi

fmt: ## Otomatik biçimlendir
	$(BACKEND) uv run ruff check --fix . && uv run ruff format .
	@if [ -f frontend/package.json ]; then $(FRONTEND) pnpm exec prettier --write .; fi

typecheck: ## mypy strict + tsc
	$(BACKEND) uv run mypy app
	@if [ -f frontend/package.json ]; then $(FRONTEND) pnpm exec tsc --noEmit; fi

test: ## Birim testleri (FakeLLM, ağ yok)
	$(BACKEND) uv run pytest -m "not integration"

test-integration: ## Entegrasyon testleri: gerçek Postgres+Redis (Docker), LLM kasetten
	$(BACKEND) uv run pytest -m integration tests/integration

seed-cassettes: ## LLM kasetlerini API anahtarsız, sentetik cevaplarla üret (Docker gerekir)
	$(BACKEND) LLM_CASSETTE=record LLM_CASSETTE_SEED=1 uv run pytest -m integration tests/integration
	@echo "Sentetik kasetler üretildi: backend/tests/integration/cassettes/"

record-cassettes: ## LLM kasetlerini gerçek API ile yeniden kaydet (ANTHROPIC_API_KEY, birkaç sent)
	$(BACKEND) LLM_CASSETTE=record uv run pytest -m integration tests/integration
	@echo "Kasetler güncellendi: backend/tests/integration/cassettes/ — diff'i inceleyip commit edin."

cov: ## Kapsam raporu (hedef ≥ %70, NFR-15)
	$(BACKEND) uv run pytest -m "not integration" --cov=app --cov-report=term-missing --cov-report=html

# ---------- Sözleşme ----------
gen-api: ## OpenAPI'den frontend tiplerini üret (schema.d.ts elle düzenlenmez)
	$(FRONTEND) pnpm exec openapi-typescript ../$(OPENAPI) -o lib/api/schema.d.ts

check-api: gen-api ## Tipler OpenAPI ile uyumlu mu? (CI bunu çalıştırır)
	@git diff --exit-code -- $(API_TYPES) || (echo "schema.d.ts güncel değil: make gen-api çalıştırıp commit edin" && exit 1)

# ---------- E2E (S4-FU-1) ----------
.PHONY: e2e e2e-stack
E2E := cd e2e &&

e2e: ## Playwright E2E, sahte API ile (Docker/anahtar yok): frontend build + 8 senaryo
	$(E2E) pnpm install --frozen-lockfile && pnpm exec playwright install chromium && pnpm exec playwright test

e2e-stack: ## Playwright E2E, çalışan yığına karşı (önce: make up, .env'de USE_FAKE_RUNNER=true)
	$(E2E) pnpm install --frozen-lockfile && E2E_MODE=stack pnpm exec playwright test

# ---------- Eval ----------
eval-smoke: ## Eval koşucusunu sahte hedefle dene (anahtar gerekmez)
	$(BACKEND) uv run python ../evals/run_eval.py --target fake --limit 3

# Gerçek deneme: make eval n=1   (derinlik varsayılan quick; bütçe .env'deki LLM_MAX_BUDGET_USD)
# Sadakati LLM ile ölç: make eval n=3 judge=llm   · Derinlik: make eval n=3 depth=standard
depth ?= quick
judge ?= lexical
eval: ## Çalışan API'ye karşı eval: make eval n=3 [depth=quick] [judge=lexical|llm]
	$(BACKEND) uv run python ../evals/run_eval.py --target api --base-url http://localhost:8000 \
		--depth $(depth) --judge $(judge) $(if $(n),--limit $(n),) $(if $(ids),--ids $(ids),)

eval-dashboard: ## evals/reports'taki koşulardan maliyet/kalite paneli: evals/reports/dashboard.html
	$(BACKEND) uv run python ../evals/dashboard.py

# make eval-baseline run=evals/reports/<koşu> spent=0.42   (spent: Console'da görülen $)
eval-baseline: ## Bir koşudan baseline raporu (evals/reports/baseline-<tarih>.md, repoya girer)
	$(BACKEND) uv run python ../evals/dashboard.py --baseline ../$(run) $(if $(spent),--spent-usd $(spent),)

# ---------- Yük + güvenlik (S4-FU-2) ----------
# make load [users=20] [duration=3m]  → infra/load/reports/<zaman>/ (CSV, HTML, özet). Ayrıntı: infra/load/README.md
.PHONY: load security
LOAD_COMPOSE := $(COMPOSE) -f infra/load/compose.load.yaml
LOAD_RUN     := $(shell date +%Y%m%d-%H%M%S)
# 8000 portu başka bir uygulamada doluysa: make load API_PORT=8099
LOAD_API     := http://localhost:$(or $(API_PORT),8000)
LOAD_DIR     := infra/load/reports/$(LOAD_RUN)
LOAD_SQL     := UPDATE users SET quota = 1000000 WHERE email = 'load@mara.local';
users    ?= 20
duration ?= 3m
load: env ## Yük testi: 20 eşzamanlı iş, sahte LLM (0 $), 2 worker; eşikleri kontrol eder
	$(LOAD_COMPOSE) up -d --build --scale worker=2 api worker
	@echo "API bekleniyor..."; for i in $$(seq 1 60); do curl -fs $(LOAD_API)/api/v1/health >/dev/null && break; sleep 2; done
	@curl -fs "$(LOAD_API)/api/v1/reports?page_size=1" >/dev/null  # yük kullanıcısını oluşturur
	$(COMPOSE) exec -T -e LOAD_SQL="$(LOAD_SQL)" postgres sh -c 'psql -U "$$POSTGRES_USER" -d "$$POSTGRES_DB" -c "$$LOAD_SQL"'
	@mkdir -p $(LOAD_DIR)
	uv tool run --from "locust>=2.32,<3" locust -f infra/load/locustfile.py --headless \
		-u $(users) -r 5 -t $(duration) --host $(LOAD_API) \
		--csv $(LOAD_DIR)/mara --html $(LOAD_DIR)/mara.html --exit-code-on-error 0 --only-summary
	uv run --no-project python infra/load/check_thresholds.py $(LOAD_DIR)/mara
	@echo "Normal geliştirme moduna dönmek için: make up"

security: ## Güvenlik taramaları (CI security iş akışının aynısı): bandit + pnpm audit + gitleaks
	$(BACKEND) uv run python -m bandit -q -c pyproject.toml -r app -ll -b ../infra/security/bandit-baseline.json
	@if [ -f frontend/package.json ]; then $(FRONTEND) pnpm audit --prod --audit-level high; fi
	docker run --rm -v "$$PWD:/repo" zricethezav/gitleaks:v8.21.2 git /repo --redact --exit-code 1

# ---------- Toplu ----------
precommit: ## Tüm dosyalarda pre-commit
	uv tool run pre-commit run --all-files

ci: lint typecheck test ## CI'ın yaptığını lokalde çalıştır

# ---------- v1.0 final (S4-FU-3) ----------
.PHONY: eval-final
# make eval-final run=evals/reports/<koşu> spent=1.23   → evals/reports/final-v1.0.md (repoya girer)
eval-final: ## Final eval raporu (kalite kapısı tablosu) — v1.0 sürüm notlarına bağlanır
	$(BACKEND) uv run python ../evals/dashboard.py --baseline ../$(run) --out ../evals/reports/final-v1.0.md \
		--note "v1.0 final eval (S4-FU-3)" $(if $(spent),--spent-usd $(spent),)
