# Banking customer-service assistant

An agentic AI assistant for a bank's most common calls (balance, "what was this debit?", cheque book, plus statements, address changes, KYC, and credit card limits), built end to end and run like a production deployment on one machine. It uses only free software.

The agent system is the centre: a coordinator, three sub-agents, three MCP tool servers, and a self-hosted model (Ollama, `qwen2.5:7b`). Around it sit the parts a bank would expect, each one tested:

- **Front end:** React (Vite) with real sign-in through Keycloak (OIDC, PKCE)
- **Edge:** HTTPS through Caddy, then an nginx gateway with rate limits, request filtering and security headers
- **Data:** PostgreSQL with migrations, one database role per service, and an append-only hash-chained audit log
- **Operations:** Prometheus, Grafana, Jaeger and Alertmanager, a runbook for every alert, backup and restore
- **Delivery:** GitHub Actions that run the unit tests on PostgreSQL, scan dependencies and images, and run the whole stack with browser and load tests
- **Proof:** end-to-end, load, and failure-injection tests, with results in [docs/results](docs/results/verification.md)

This is a portfolio project, not a bank's system. [What it does not cover](#what-this-does-not-cover) says what is missing.

| Read this | For |
|---|---|
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | The design, built in 14 steps, and the production pass after them |
| [docs/DECISIONS.md](docs/DECISIONS.md) | Why it is built this way, and what each choice costs |
| [docs/THREAT_MODEL.md](docs/THREAT_MODEL.md) | What could go wrong, what stops it, and which test checks that |
| [docs/SLO.md](docs/SLO.md) and [docs/RUNBOOK.md](docs/RUNBOOK.md) | Service levels, and what to do when an alert fires |
| [docs/results/verification.md](docs/results/verification.md) and [chaos.md](docs/results/chaos.md) | What was run and what it showed |
| [docs/COURSE.md](docs/COURSE.md) | The React and Python concepts behind the code, and which file implements each step |

```text
Browser ──HTTPS──> Caddy (:8443) ──> nginx gateway ──> /auth ──> Keycloak ──┐
                                                   └─> /api  ──> API x2 ──┤
                                                                  ├─> Ollama (model)
                                                                  ├─> accounts-mcp     ─┐
                                                                  ├─> transactions-mcp ─┼─> PostgreSQL
                                                                  └─> service-mcp      ─┘
```

## Run it

You need Docker Desktop with about 10 GB of memory for the full stack and the model, about 8 GB of disk, and Python 3 for the setup script.

```bash
make init       # creates .env with fresh random secrets and prints the demo password, once
make up         # builds and starts everything with the local model
```

The first start builds the images and downloads the model (about 4.7 GB) into a Docker volume. `make up` waits until every service is healthy. To follow the download: `docker compose logs -f ollama-pull`.

Open [https://localhost:8443](https://localhost:8443). The certificate comes from Caddy's own certificate authority, so the browser warns until you trust it once with `make trust-ca` (it asks for your password). Plain HTTP on port 8080 redirects to HTTPS.

Sign in on the Keycloak page as one of the demo customers. All three use the demo password that `make init` printed, which is also `DEMO_PASSWORD` in `.env`.

| Username | Who |
|---|---|
| `priya` | One savings account |
| `rohan` | Savings and current accounts, a credit card, and permission to raise the card limit |
| `meera` | One savings account, KYC pending |

Stop with `make down`. The data stays in Docker volumes. `docker compose down -v` deletes the volumes too, which resets the bank data and downloads the model again.

The first answer after starting is slow while the model loads into memory.

## Things to try

- As Priya: "What is my balance?", then "Get me my balance along with the last 5 transactions". The second question is answered by two agents.
- As Priya: "What was the 890 rupee debit?"
- As Rohan: "What is the balance in my current account?", then "And the last 2 transactions on that account?". The second question relies on the session remembering which account.
- As Meera: "Send me a cheque book". The assistant shows a summary and orders it only after you reply "yes".
- As Priya: "Increase my credit card limit". Priya isn't entitled, so the tool is never offered.
- As Priya: "My card 4111 1111 1111 1111 was charged twice". The card number is masked before it is stored or sent to a model.

## Look inside

`make up-obs` starts the stack plus the monitoring tools. They are only reachable from this machine.

| What | Where |
|---|---|
| Grafana dashboard "Banking assistant" | [http://localhost:3000](http://localhost:3000), user `admin`, password `GRAFANA_ADMIN_PASSWORD` in `.env` |
| Traces across the API, tool servers and database | [http://localhost:16686](http://localhost:16686) (Jaeger) |
| Metrics and alert rules | [http://localhost:9090](http://localhost:9090) (Prometheus) |
| Alerts | [http://localhost:9093](http://localhost:9093) (Alertmanager) |
| Logs, one JSON line per agent, model and tool call with a trace id | `make logs s=api` |
| Is the audit log intact? | `make verify-audit` |

Message text is never logged.

## Check it

`make help` lists everything. The checks, from fastest to slowest:

| Command | What it runs | Needs |
|---|---|---|
| `make test` | Backend lint, security analysis, and 85 tests against a real PostgreSQL | Docker, Python 3.12+ and `python3 -m venv .venv && .venv/bin/pip install -r backend/requirements-dev.txt` |
| `make test-web` | Front-end unit tests and build, inside Docker | Docker |
| `make up-test` | Starts the stack with a fake model, a test sign-in client, and relaxed rate limits. Everything else is real. Stop it with `make down-test` | Docker |
| `python3 scripts/smoke.py` | 16 black-box checks through the HTTPS door: sign-in, isolation between customers, writes, blocked endpoints | `make up-test` |
| `make e2e` | 15 Playwright browser tests, including the real Keycloak sign-in | `make up-test` |
| `make load` | k6 load test, 20 customers for 90 seconds, fails if a service level in [docs/SLO.md](docs/SLO.md) is missed | `make up-test` |
| `make chaos` | Crashes or stops each dependency in turn and checks what a customer sees and how long recovery takes | `make up-test` |
| `make scan` | Trivy scan of both built images, fails on a fixable HIGH or CRITICAL finding | Docker, after a build |
| `make backup`, `make restore f=...` | Dump the database, and restore it with the roles and audit chain re-checked | A running stack |
| `make eval` | 15 conversations, including red-team ones, against the real model. Fails under 85% | `make test-db`, and Ollama running on this machine at `127.0.0.1:11434` with `qwen2.5:7b` pulled. The Docker one has no published port |

GitHub Actions (`.github/workflows/checks.yml`) runs the backend checks with dependency audit, the front-end tests and audit, the image scan, and a job that starts the whole stack and runs the smoke, browser and load tests. Chaos and the model evaluation run by hand.

## Configuration

Settings come from `.env` (made by `make init`) and `docker-compose.yml`. The ones you are most likely to change:

| Variable | Default | Meaning |
|---|---|---|
| `MODEL` | `qwen2.5:7b` | Ollama model for every agent |
| `THIRD_PARTY_LLM_URL`, `THIRD_PARTY_MODEL`, `THIRD_PARTY_API_KEY` | empty | Optional OpenAI-compatible model for routing. Empty means Ollama stands in. Routing text is always redacted first. |
| `SESSION_IDLE_MINUTES` | `15` | A chat expires after this long without a message |
| `MAX_STEPS_PER_TURN`, `MAX_TOOL_CALLS_PER_TURN`, `MAX_TOKENS_PER_TURN`, `MAX_TOKENS_PER_SESSION` | `10`, `6`, `24000`, `150000` | Cost tracker caps |
| `CHAT_RATE`, `LOGIN_RATE` | `2r/s`, `20r/m` | Gateway rate limits per client address |

Every secret in `.env` is generated and different. `.env` is git-ignored.

## Project layout

```text
backend/
  app/            API, auth, authorisation, sessions, redaction, audit, cost, observability, tracing
  app/agents/     coordinator, sub-agent tool loop, MCP client, prompts
  bank/           the bank's internal APIs, over PostgreSQL
  db/             connection pools, roles, migrations runner, seed
  migrations/     Alembic: schema, sessions, audit log, least-privilege grants
  mcp_servers/    accounts, transactions, and service MCP servers
  fakellm/        a fake model server for repeatable tests
  evals/          agent evaluation suite
  tests/          unit and database tests
frontend/         React app (Vite), tests with Vitest
edge/             nginx gateway and the image that bundles the React build
caddy/            HTTPS in front of the gateway
keycloak/         the bank realm: client, roles, demo customers
observability/    Prometheus rules, Grafana dashboard, Alertmanager
e2e/              Playwright browser tests
loadtest/         k6 load test and its latest result
scripts/          init_env, smoke, chaos, backup, restore, scan
docs/             architecture, decisions, threat model, SLOs, runbook, results
```

## What this does not cover

- **It has never run for real customers**, on a cloud, or on more than one machine. The service levels are targets, not measurements over time.
- **The real model's speed and quality** are not what the load and browser tests measure, because those use a fake model. Only `make eval` exercises the real one.
- **Single instance of PostgreSQL and Keycloak**, with no failover.
- **Secrets are in a file**, backups are unencrypted files on the same machine, and nothing pages a person when an alert fires.
- **The third-party model and the managed WAF are stand-ins.** The local model plays the first, and nginx rules play the second.
- **No compliance work.** Nothing here is mapped to RBI or any other regulation, and there is no consent or data-retention handling.

The full list, with the reasoning, is in [docs/THREAT_MODEL.md](docs/THREAT_MODEL.md) and [docs/RUNBOOK.md](docs/RUNBOOK.md).

## Troubleshooting

- **The browser shows "The assistant is unavailable right now."** The model is still downloading or loading, or the database is down. Check `make ps`, then `docker compose logs ollama-pull`.
- **`run make init` when starting.** `.env` is missing. Run `make init`.
- **Port 8443, 8080 or 3000 is already in use.** Stop what is using it, or change the left-hand port in `docker-compose.yml`.
- **"Too many requests."** The gateway allows about 2 chat messages a second per client. Wait a moment.
- **Signed out after reloading the page.** Deliberate: the token is kept only in memory. The reload signs you in again without asking for the password while your Keycloak session is alive.
- **Keycloak takes about a minute on first start.** `make up` waits for it.
- **Ollama was also installed with Homebrew.** That copy is not used. If it is running, it doesn't conflict, because the Docker Ollama has no published port.
