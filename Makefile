.PHONY: help init up up-obs up-test down down-test logs ps test test-db test-web lint e2e load chaos \
        backup restore verify-audit trust-ca scan eval seed-reset

COMPOSE      := docker compose
LLM          := --profile llm
OBS          := --profile observability
TEST         := -f docker-compose.yml -f docker-compose.test.yml
TEST_ENV     := KEYCLOAK_REALM_DIR=./keycloak/generated
PY           := .venv/bin/python
PG_TEST_NAME := banking-pg-test

help:  ## Show this list
	@grep -E '^[a-zA-Z_-]+:.*?## ' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*?## "} {printf "  %-14s %s\n", $$1, $$2}'

init:  ## Create .env with fresh random secrets (once)
	@python3 scripts/init_env.py

up:  ## Start the full stack with the local model: https://localhost:8443
	$(COMPOSE) $(LLM) up -d --build --wait
	@echo "Open https://localhost:8443  (run 'make trust-ca' once to remove the browser warning)"

up-obs:  ## Start the full stack plus Grafana, Prometheus, Jaeger, Alertmanager
	OTEL_EXPORTER_OTLP_ENDPOINT=http://jaeger:4318 $(COMPOSE) $(LLM) $(OBS) up -d --build --wait
	@echo "Grafana http://localhost:3000   Prometheus http://localhost:9090   Jaeger http://localhost:16686   Alertmanager http://localhost:9093"

up-test:  ## Start the stack with the fake model for e2e and load tests
	$(PY) scripts/make_test_realm.py
	$(TEST_ENV) OTEL_EXPORTER_OTLP_ENDPOINT=http://jaeger:4318 $(COMPOSE) $(TEST) $(OBS) up -d --build --wait

down:  ## Stop the stack (data is kept)
	$(COMPOSE) $(LLM) $(OBS) down

down-test:  ## Stop the test stack and delete its data
	$(TEST_ENV) $(COMPOSE) $(TEST) $(OBS) --profile e2e --profile load down -v

logs:  ## Follow logs (make logs s=api)
	$(COMPOSE) $(LLM) $(OBS) logs -f --tail=100 $(s)

ps:  ## Show service health
	$(COMPOSE) $(LLM) $(OBS) ps

# ---- Tests ---------------------------------------------------------------------------------
test-db:  ## Start the throwaway PostgreSQL that backend tests use (port 55432)
	@docker inspect $(PG_TEST_NAME) >/dev/null 2>&1 || docker run -d --name $(PG_TEST_NAME) \
	  -e POSTGRES_PASSWORD=devadminpassword123 -p 55432:5432 postgres:16.6-alpine >/dev/null
	@until docker exec $(PG_TEST_NAME) pg_isready -U postgres >/dev/null 2>&1; do sleep 1; done

lint:  ## Lint and static analysis (backend)
	cd backend && ../.venv/bin/ruff check . && ../.venv/bin/bandit -q -r app bank db mcp_servers fakellm -ll

test: test-db lint  ## Backend tests against real PostgreSQL
	cd backend && ../.venv/bin/python -m pytest -q

test-web:  ## Front-end unit tests and build, in Docker (no local Node needed)
	docker run --rm -v "$(CURDIR)/frontend:/web" -w /web node:20.18-alpine sh -c "npm install --no-audit --no-fund >/dev/null && npm test && npm run build"

e2e:  ## Browser tests (Playwright) against the test stack
	$(TEST_ENV) $(COMPOSE) $(TEST) --profile e2e run --rm playwright

load:  ## Load test (k6) against the test stack; results go to loadtest/results
	$(TEST_ENV) $(COMPOSE) $(TEST) --profile load run --rm k6 run /loadtest/chat.js

eval:  ## Evaluation suite against the real local model (slow)
	cd backend && ../.venv/bin/python -m evals.run

# ---- Operations ----------------------------------------------------------------------------
backup:  ## Dump the database to backups/
	scripts/backup.sh

restore:  ## Restore a dump: make restore f=backups/<file>.dump
	scripts/restore.sh $(f)

verify-audit:  ## Check the audit log's hash chain
	$(COMPOSE) exec -T postgres psql -U postgres -d assistant -tAc "SELECT checked, coalesce(first_bad_id::text, 'chain intact') FROM audit_verify()"

chaos:  ## Kill things on purpose and check the system recovers (needs make up-test)
	python3 scripts/chaos.py

trust-ca:  ## Trust Caddy's local CA in the macOS keychain (asks for your password)
	@mkdir -p certs
	$(COMPOSE) cp caddy:/data/caddy/pki/authorities/local/root.crt certs/caddy-root.crt
	sudo security add-trusted-cert -d -r trustRoot -k /Library/Keychains/System.keychain certs/caddy-root.crt

scan:  ## Vulnerability scan of the built images (Trivy)
	scripts/scan.sh

seed-reset:  ## DEMO ONLY: reload the three demo customers (wipes their requests)
	$(COMPOSE) run --rm migrate python -c "import os, psycopg; from db import seed; c = psycopg.connect(os.environ['DATABASE_OWNER_URL'], autocommit=True); seed.reset(c)"
