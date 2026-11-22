# Service levels

What "working" means for this system, how it is measured, and which alert fires when it is not. The load test (`loadtest/chat.js`) fails when it misses these numbers, and the alert rules in `observability/prometheus/alerts.yml` watch the same signals on a running stack.

These are targets for the lab. Nobody has run this with real customers, so the numbers come from the design and from the load test below, not from a year of data.

## Objectives

| # | What the customer experiences | Target | How it is measured | Alert |
|---|---|---|---|---|
| 1 | A chat message gets an answer, not a server error | 99% of chat requests over 30 days are not a 5xx (error budget: 1%) | `assistant_http_requests_total{route="/api/chat"}` | `ChatErrorBudgetBurn` pages when more than 2% fail over 10 minutes |
| 2 | The answer arrives in reasonable time | p95 under 45 s with the real 7B model on a laptop CPU. p95 under 2 s for everything except the model | `assistant_http_request_seconds` histogram. The load test measures the second figure with a fake model | `ChatSlow` raises a ticket at p95 over 45 s for 10 minutes |
| 3 | Signed-in customers keep working while the identity provider is down | Chat is unaffected for the life of the token (5 minutes) | Chaos scenario "Stop Keycloak" | `KeycloakDown` pages |
| 4 | A dependency failure gives a clear message and not a hang or a crash | Chat answers 503 with a plain sentence within 1 s of a database, model, or tool-server failure | Chaos scenarios, see `docs/results/chaos.md` | `DatabaseDown`, `McpServerDown`, `ModelErrors` |
| 5 | Nothing a customer did goes unrecorded | Every write to bank data has an audit row in the same transaction. The hash chain verifies after load and after failures | `audit_verify()` after every load and chaos run | `AuditAppendFailures` pages on any failed append |
| 6 | A lost database can be rebuilt | Restore from the latest dump, services back, audit chain intact | `make backup`, `make restore`, drill in `docs/results/verification.md` | None. Backups are taken by hand in this lab |

## What the load test proves

`make up-test && make load`: 20 concurrent customers for 90 seconds, a mix of balances, transactions, statements, cheque-book previews and confirmations, and free-text questions, all through the public HTTPS door with real Keycloak tokens.

The thresholds in the script are the objectives above, applied to everything except the model:

- Under 1% of requests fail.
- Chat turn p95 under 2 s and p99 under 4 s.
- Over 99% of the response checks pass.

Latest result: [loadtest/results/latest.txt](../loadtest/results/latest.txt). The model in this test is a fake that answers in 150 ms, so the run measures TLS, the gateway, token verification, sessions, tool servers, PostgreSQL, and audit writes. It says nothing about how fast the real model is.

## What is not covered

- **Real-model latency under load.** One 7B model on one machine answers one request at a time. Objective 2 is a target, not a measurement.
- **Capacity limits.** The test stopped at 20 users. Nobody found where it breaks.
- **Availability over 30 days.** The lab runs on one machine, so objective 1 is checked by the alert rule and the load test, not by a month of history.
