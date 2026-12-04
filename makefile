# ============================================================
# Chowdeck Intelligence Platform - developer commands
#
#   make            list every command
#   make bootstrap  first-time setup: env file, deps, containers, migrations
#
# Works on Linux, macOS and Windows (GNU make + Git for Windows' sh).
# Every target has a "## description" so `make help` documents itself
# (rendered by scripts/make_help.py, so no grep/awk is needed).
# ============================================================

.DEFAULT_GOAL := help

PKG     := chowdeck_intelligent_platform
UV      := uv run
DC      := docker compose
PROFILE ?= small

.PHONY: help bootstrap env install \
        up down restart ps logs psql duckdb urls db-reset \
        migrate migrate-status migrate-plan erd \
        generate generate-next generate-fresh generate-dry \
        lint format test check clean

##@ Setup

help: ## Show this help
	@uv run --no-project python scripts/make_help.py $(firstword $(MAKEFILE_LIST))

bootstrap: env install up migrate ## First-time setup: .env, deps, containers, migrations

env: ## Create .env from .env.example if it does not exist
	@if [ -f .env ]; then echo ".env already exists - leaving it alone"; \
	else cp .env.example .env && echo "Created .env from .env.example"; fi

install: ## Install Python dependencies (including dev tools) with uv
	uv sync

##@ Infrastructure (Docker)

up: ## Start Postgres and pgAdmin, wait until healthy
	$(DC) up -d --wait

down: ## Stop containers (data is kept)
	$(DC) down

restart: down up ## Restart containers

ps: ## Show container status
	$(DC) ps

logs: ## Follow container logs (make logs SERVICE=postgres)
	$(DC) logs -f $(SERVICE)

duckdb: ## Open a DuckDB shell on data/warehouse/chowdeck.duckdb, with s3:// pointed at MinIO
	$(DC) --profile tools run --rm duckdb

urls: ## Show the local web UIs
	@echo "pgAdmin   http://127.0.0.1:5050"
	@echo "MinIO     http://127.0.0.1:9001   (login: MINIO_ROOT_USER / MINIO_ROOT_PASSWORD from .env)"
	@echo "Metabase  http://127.0.0.1:3000   (first visit: create the admin account)"

psql: ## Open a psql shell inside the Postgres container
	$(DC) exec postgres sh -c 'psql -U "$$POSTGRES_USER" -d "$$POSTGRES_DB"'

db-reset: ## DESTROY all volumes (Postgres, pgAdmin, MinIO, Metabase) and re-migrate (CONFIRM=yes)
	@if [ "$(CONFIRM)" != "yes" ]; then \
		echo "This deletes ALL volumes: Postgres, pgAdmin, MinIO buckets and Metabase. Re-run with CONFIRM=yes"; exit 1; fi
	$(DC) down -v
	$(MAKE) up migrate

##@ Database migrations

migrate: ## Apply pending SQL migrations
	$(UV) python -m $(PKG).db.migrations up

migrate-status: ## Show applied / pending / changed migrations
	$(UV) python -m $(PKG).db.migrations status

migrate-plan: ## Show which migrations would run, without applying
	$(UV) python -m $(PKG).db.migrations up --dry-run

erd: ## Redraw the source ERD (docs/erd/*.svg, *.png) - needs Graphviz
	uv run --no-project python scripts/build_erd.py

##@ Data generation

GEN := $(UV) python -m $(PKG).data_generation.cli --profile $(PROFILE)

generate: ## Generate + load data, resuming if interrupted (PROFILE=small|dev|full|stress, UNTIL=N to stop after batch N)
	$(GEN) $(if $(UNTIL),--until-batch $(UNTIL))

generate-next: ## Load just the next time batch (one simulated week) - what a scheduler runs (N=2 for more)
	$(GEN) --next $(or $(N),1)

generate-fresh: ## Empty the app tables and regenerate from scratch (PROFILE=..., UNTIL=N)
	$(GEN) --fresh $(if $(UNTIL),--until-batch $(UNTIL))

generate-dry: ## Generate and validate in memory only; the database is not touched
	$(GEN) --dry-run

##@ Quality

lint: ## Lint and check formatting with ruff
	$(UV) ruff check src tests
	$(UV) ruff format --check src tests

format: ## Auto-fix lint issues and format code
	$(UV) ruff check --fix src tests
	$(UV) ruff format src tests

test: ## Run the test suite
	$(UV) pytest

check: lint test ## Run lint + tests (what CI runs)

clean: ## Remove Python caches and test artefacts
	@find . -path ./.venv -prune -o -type d \
		\( -name __pycache__ -o -name .pytest_cache -o -name .ruff_cache \) -print \
		| xargs rm -rf
	@echo "Cleaned caches"
