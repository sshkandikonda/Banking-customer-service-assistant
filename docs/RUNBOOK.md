# Runbook

What to do when an alert fires or a customer reports a problem. The headings match the `runbook:` links in `observability/prometheus/alerts.yml`.

Commands assume the project folder and the normal stack (`make up`). To run any `docker compose` command, `make ps`, `make logs`, `make verify-audit`, `make backup` or `make restore` against the test stack (`make up-test`), set these first. Compose reads `COMPOSE_FILE` itself:

```bash
export COMPOSE_FILE=docker-compose.yml:docker-compose.test.yml KEYCLOAK_REALM_DIR=./keycloak/generated
```

## First look

```bash
make ps                                   # which service is unhealthy?
make logs s=api                           # one JSON line per agent, model, and tool call, with a trace id
```

- **Grafana** [http://localhost:3000](http://localhost:3000): the "Banking assistant" dashboard. Admin password is `GRAFANA_ADMIN_PASSWORD` in `.env`.
- **Jaeger** [http://localhost:16686](http://localhost:16686): search by service `api`, find the slow or failed turn, and follow it through the tool servers (`mcp-accounts`, `mcp-transactions`, `mcp-service`) and PostgreSQL. The trace id is also in the logs and the audit row.
- **Prometheus** [http://localhost:9090](http://localhost:9090) and **Alertmanager** [http://localhost:9093](http://localhost:9093).

The observability services only run after `make up-obs` (or `make up-test`).

## API down

Alerts: `ApiDown` (page), `ApiReplicaDown` (ticket).

There are two API replicas behind the gateway. One down is degraded, not an outage: the chaos test shows 20 of 20 requests served by the other replica while one was killed.

1. `make ps`. Look for an `api` container that is not `healthy`.
2. `make logs s=api`. A crash loop usually points at a missing secret or a failed database connection.
3. `docker compose up -d api` recreates the replicas. Docker also restarts a crashed container by itself (`restart: unless-stopped`).
4. If both are down, check [database down](#database-down) first. The API stays up without PostgreSQL, so a dead API is usually something else.

## Database down

Alerts: `DatabaseDown` (page), `PostgresConnectionsHigh` (ticket).

Symptom: chat answers 503 "The assistant is unavailable right now." and `/api/ready` returns 503 while `/api/health` returns 200. The API deliberately stays up and does not restart, so there is no restart storm.

1. `docker compose ps postgres`, then `docker compose logs --tail=100 postgres`.
2. `docker compose up -d postgres`. Chat recovers about 4 seconds after the database returns, without restarting anything else.
3. High connection use: look at `pg_stat_activity_count` in Grafana. Each service has its own role, so the role name shows who is holding connections.
4. If the data itself is damaged, see [restore from backup](#restore-from-backup).

## Keycloak down

Alert: `KeycloakDown` (page).

New sign-ins fail with a 504. Customers who are already signed in keep chatting until their access token expires (5 minutes), and the API checks tokens against cached public keys, so it does not call Keycloak per request.

1. `docker compose logs --tail=100 keycloak`. It needs PostgreSQL. Fix the database first if that is down.
2. `docker compose up -d keycloak`. Sign-in worked again 11 seconds after restart in the chaos run. Keycloak is the slowest service to start.

## MCP server down

Alerts: `McpServerDown` (page), `ToolErrors` (ticket).

Each of the three tool servers (`accounts-mcp`, `transactions-mcp`, `service-mcp`) fails on its own. A question that needs a dead server gets "Bank services are unavailable right now. Try again shortly." Questions that don't need it still work.

1. The alert label `server` says which one.
2. `docker compose logs --tail=100 <server>-mcp`, then `docker compose up -d <server>-mcp`.
3. Recovery is 4 to 5 seconds in the chaos run.

## High error rate

Alert: `ChatErrorBudgetBurn` (page).

1. In Prometheus, split the 5xx by cause: `sum by (status) (rate(assistant_http_requests_total{route="/api/chat"}[10m]))`.
2. Check the dependency alerts that fire at the same time. Most chat 5xx come from the database, a tool server, or the model, and each has its own section here.
3. Pick a failed request from the logs, copy its trace id, and open it in Jaeger to see which span failed.

## Slow replies

Alerts: `ChatSlow`, `ModelErrors` (tickets).

1. Check where the time goes in a Jaeger trace: model call, tool call, or database.
2. The first answer after the model server starts is slow while the model loads into memory. That is expected.
3. A 7B model on CPU answers one request at a time, so concurrent users queue. Lower `MAX_TOKENS_PER_TURN` or use a smaller model (`MODEL` in `.env`) if this is a steady problem.
4. `ModelErrors` means calls to the model are failing outright. Check `docker compose logs ollama` and that `ollama-pull` finished.

## Audit failures

Alert: `AuditAppendFailures` (page).

The audit log is append-only and hash-chained, and every write to bank data appends its row in the same transaction, so a bank write never happens without one. A failed append on a read-only question is logged and counted but does not stop the reply.

1. `docker compose logs api | grep audit`.
2. Check the chain: `make verify-audit`. It prints the number of rows checked and `chain intact`, or the id of the first bad row.
3. A broken chain means someone changed or removed a row. Treat it as a security incident: take a backup first (`make backup`), then investigate who held the owner role.

## Auth failures

Alerts: `AuthFailureSpike`, `RateLimitingActive` (tickets).

- **Invalid tokens**: could be token guessing, or a clock or key problem. Check that the host clock is right and that Keycloak's keys have not rotated unexpectedly.
- **Rate limiting (429)**: the gateway allows about 2 chat requests a second and 20 sign-in attempts a minute per client address. One noisy client shows in the gateway logs: `docker compose logs edge | grep 429`.
- Keycloak locks an account after 5 failed passwords (brute-force protection). To unlock a customer, use the admin console on the internal network. It is not reachable from outside.

## Restore from backup

```bash
make backup                                   # writes backups/assistant-<time>.dump and backups/keycloak-<time>.dump
make restore f=backups/assistant-<time>.dump  # REPLACES the assistant database
```

`make restore` stops the API and the tool servers, drops and reloads the schema from the dump, re-applies the database roles and grants, starts the services again, and prints the audit chain result. The restore was drilled on the test stack: see `docs/results/verification.md`.

- The dump format is PostgreSQL's custom format. `backup.sh` lists the contents of every dump after writing it, because a dump that cannot be listed is not a backup.
- Backups are files in `backups/`, which is git-ignored and unencrypted. Move them somewhere safe, and encrypt them if the data were real.
- The Keycloak dump (customer sign-in accounts) is taken but its restore has not been drilled.
- Dumps are taken by hand. Nothing schedules them.

## Rotating secrets

`python3 scripts/init_env.py --rotate` adds any missing secrets and keeps existing ones. To rotate a secret, delete its line from `.env`, run the command, and recreate the service that uses it. Database passwords are applied by `db/bootstrap.py` when the `migrate` job runs, which happens on every `make up`.

## Shipping a change

1. `make lint test` for the backend, `make test-web` for the frontend.
2. `make up-test`, then `python3 scripts/smoke.py`, `make e2e`, `make load`.
3. `make scan` for image vulnerabilities.
4. `make eval` against the real model if a prompt, a model, or a tool changed.
5. Open a pull request. GitHub Actions runs steps 1 to 3 on its own.

## Known gaps

Things this lab does not do, so nobody assumes it does: no scheduled or off-host backups, no encryption of backup files, no secrets manager (secrets live in `.env`), no automatic failover of PostgreSQL or Keycloak (one instance each), one machine, no paging system behind Alertmanager.
