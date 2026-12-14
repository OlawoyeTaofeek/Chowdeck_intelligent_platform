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
# Every optional profile, so down/ps/logs also see Spark, lineage, metadata, tools.
DC_ALL  := $(DC) --profile spark --profile lineage --profile metadata --profile trino --profile tools
PROFILE ?= small

.PHONY: help bootstrap env install \
        up down restart ps logs psql duckdb urls db-reset \
        up-spark up-lineage up-metadata up-trino up-all spark-sql trino jupyter-token platform-psql \
        migrate migrate-status migrate-plan erd \
        generate generate-next generate-fresh generate-dry \
        ingest bronze dq-bronze audit simulate-weekly \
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

up: ## Start the core stack (Postgres, pgAdmin, MinIO, Metabase, Polaris), wait until healthy
	$(DC) up -d --wait

up-spark: ## Core + Spark cluster, History Server, Spark Connect, JupyterLab
	$(DC) --profile spark up -d --wait

up-lineage: ## Core + Marquez lineage (API :5000, UI :3001)
	$(DC) --profile lineage up -d --wait

up-metadata: ## Core + OpenMetadata (UI :8585) - heavy, ~3 GB
	$(DC) --profile metadata up -d --wait

up-trino: ## Core + Trino query engine (SQL :8088, catalogs lakehouse + postgres)
	$(DC) --profile trino up -d --wait

up-all: ## Everything: core + spark + lineage + metadata + trino (needs ~14 GB for Docker)
	$(DC) --profile spark --profile lineage --profile metadata --profile trino up -d --wait

down: ## Stop all containers, every profile (data is kept)
	$(DC_ALL) down

restart: down up ## Restart containers

ps: ## Show container status (every profile)
	$(DC_ALL) ps

logs: ## Follow container logs (make logs SERVICE=postgres)
	$(DC_ALL) logs -f $(SERVICE)

duckdb: ## Open a DuckDB shell on data/warehouse/chowdeck.duckdb, with s3:// pointed at MinIO
	$(DC) --profile tools run --rm duckdb

spark-sql: ## Spark SQL shell on the cluster (lakehouse catalog = Polaris); needs up-spark
	$(DC) --profile spark exec spark-connect spark-sql

jupyter-token: ## Print the JupyterLab URL with its token
	@$(DC) --profile spark exec jupyter sh -c 'echo "http://127.0.0.1:8888/lab?token=$$JUPYTER_TOKEN"'

trino: ## Trino CLI (catalogs: lakehouse, postgres); needs up-trino
	$(DC) --profile trino exec trino trino --catalog lakehouse

platform-psql: ## psql on the platform database (Polaris / Marquez / OpenMetadata)
	$(DC) exec platform-db psql -U platform -d postgres

urls: ## Show the local web UIs
	@echo "pgAdmin        http://127.0.0.1:5050"
	@echo "MinIO          http://127.0.0.1:9001    (login: MINIO_ROOT_USER / MINIO_ROOT_PASSWORD from .env)"
	@echo "Metabase       http://127.0.0.1:3000    (first visit: create the admin account)"
	@echo "Polaris API    http://127.0.0.1:8181/api/catalog   (catalog: chowdeck)"
	@echo "--- make up-spark"
	@echo "Spark master   http://127.0.0.1:8090"
	@echo "Spark worker   http://127.0.0.1:8091"
	@echo "Spark driver   http://127.0.0.1:4040    (live jobs of the Spark Connect session)"
	@echo "Spark history  http://127.0.0.1:18080"
	@echo "Spark Connect  sc://127.0.0.1:15002"
	@echo "JupyterLab     http://127.0.0.1:8888    (token: JUPYTER_TOKEN from .env)"
	@echo "--- make up-lineage"
	@echo "Marquez        http://127.0.0.1:3001    (API http://127.0.0.1:5000)"
	@echo "--- make up-metadata"
	@echo "OpenMetadata   http://127.0.0.1:8585    (admin@open-metadata.org / admin)"
	@echo "--- make up-trino"
	@echo "Trino UI       http://127.0.0.1:8088/ui (any username; SQL clients: 127.0.0.1:8088, Metabase: trino:8080)"

psql: ## Open a psql shell inside the Postgres container
	$(DC) exec postgres sh -c 'psql -U "$$POSTGRES_USER" -d "$$POSTGRES_DB"'

db-reset: ## DESTROY all volumes (source DB, MinIO, catalog, lineage, metadata, BI) and re-migrate (CONFIRM=yes)
	@if [ "$(CONFIRM)" != "yes" ]; then \
		echo "This deletes ALL volumes: Postgres, pgAdmin, MinIO buckets, Metabase, platform-db (Polaris catalog, Marquez, OpenMetadata) and Spark event logs. Re-run with CONFIRM=yes"; exit 1; fi
	$(DC_ALL) down -v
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

generate: ## Generate + load data, resuming if interrupted (PROFILE=small|dev|large|full|stress, UNTIL=N to stop after batch N)
	$(GEN) $(if $(UNTIL),--until-batch $(UNTIL))

generate-next: ## Load just the next time batch (one simulated week) - what a scheduler runs (N=2 for more)
	$(GEN) --next $(or $(N),1)

generate-fresh: ## Empty the app tables and regenerate from scratch (PROFILE=..., UNTIL=N)
	$(GEN) --fresh $(if $(UNTIL),--until-batch $(UNTIL))

generate-dry: ## Generate and validate in memory only; the database is not touched
	$(GEN) --dry-run

##@ Pipelines

# make exports command-line variables to recipes, and dlt reads an env var FULL_REFRESH as its
# deprecated alias for dev_mode (a new, timestamped landing dataset on every run). Keep it out.
unexport FULL_REFRESH

ingest: ## Extract Postgres -> s3://landing with dlt (TABLES="orders customers", FULL_REFRESH=1)
	$(UV) python -m $(PKG).ingestion.pipeline $(if $(TABLES),--tables $(TABLES)) $(if $(FULL_REFRESH),--full-refresh)

bronze: ## Merge new landing loads into the Iceberg bronze tables (TABLES="...", REBUILD=1); needs up-spark
	$(UV) python -m $(PKG).lakehouse.bronze $(if $(TABLES),--tables $(TABLES)) $(if $(REBUILD),--rebuild)

dq-bronze: ## Great Expectations checks on bronze; warns, never blocks (TABLES="...", CONTRACT=1 to snapshot columns)
	$(UV) python -m $(PKG).validation.bronze_dq $(if $(TABLES),--tables $(TABLES)) $(if $(CONTRACT),--write-contract)

audit: ## Check bronze against the generator's answer key (sim.changes) and Postgres row counts
	$(UV) python -m $(PKG).lakehouse.audit

simulate-weekly: ## Run like production, one week at a time: generate-next, ingest, bronze (WEEKS=4)
	@for i in $$(seq 1 $(or $(WEEKS),1)); do \
		echo "=== simulated week $$i of $(or $(WEEKS),1) ==="; \
		$(GEN) --next 1 && "$(MAKE)" --no-print-directory ingest && "$(MAKE)" --no-print-directory bronze || exit 1; \
	done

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
