# Decisions

The choices that shaped the system, what the alternatives were, and what each one costs. Short on purpose. Each entry says what was decided, why, and what it gives up.

## 1. Free and local only

Everything runs from `docker compose` on one machine with free software. No cloud account is needed.

- **Why:** anyone reviewing the project can run it, and it costs nothing.
- **Gives up:** nothing here has run on a real cloud, so autoscaling, managed databases, and real network boundaries are not shown. Where a production system would use a managed service, a local one stands in and the docs name it.

## 2. PostgreSQL replaces the JSON file and SQLite

The bank data, the sessions, and the audit log live in one PostgreSQL, with schema changes made by Alembic migrations.

- **Why:** the first version kept the bank in a JSON file and sessions in SQLite. A file lock only protects one process, so two API replicas could not share it. PostgreSQL gives transactions, per-service roles, and a place to enforce the audit rules.
- **Gives up:** a heavier stack, and tests that need a real database (`make test-db`). The tests use a real PostgreSQL on purpose. A mock would not catch a grant or a trigger that is wrong.

## 3. One database role per service

The API, and each of the three tool servers, connect as their own role with only the grants they need. Nobody but the owner role can touch the audit table.

- **Why:** a bug or a compromise in one service stays inside that service's reach. A balance question cannot change an address even if the model is manipulated.
- **Gives up:** setup code (`db/bootstrap.py`, migration `0004`) and a restore script that has to re-apply grants.

## 4. Keycloak with authorization code and PKCE

Sign-in is a real OpenID Connect server. The React app redirects to it, and the API checks RS256 tokens against its published keys.

- **Why:** the first version had a demo login server signing tokens with a shared secret and passwords in a file. That is the thing most unlike a bank. A real identity provider also gives brute-force lockout, single sign-on, and key rotation for free.
- **Gives up:** about a gigabyte of memory and the slowest start of any service. Tokens are kept in memory only, so a page reload goes through Keycloak again. It's silent when the Keycloak session is still valid, but it is a redirect.
- **Alternative rejected:** the password grant is simpler, but the app would handle passwords, which is the thing OIDC exists to avoid. It exists in the test stack only, for the load test.

## 5. Caddy for TLS in front of nginx

Caddy terminates HTTPS with its own local certificate authority and hands the request to nginx. nginx keeps rate limiting and request filtering.

- **Why:** Caddy gives real HTTPS with no setup, but its rate limiting needs a plugin the standard image does not include. nginx does it natively.
- **Gives up:** two proxies to understand, and a browser warning until you run `make trust-ca` once.

## 6. A hash-chained audit log in the database

Every write to bank data appends an audit row in the same transaction. Each row holds the hash of the one before it. Triggers refuse UPDATE, DELETE, and TRUNCATE, and `audit_verify()` walks the chain.

- **Why:** an audit trail that anyone with write access can edit is not an audit trail. The chain makes tampering detectable, even by a database superuser.
- **Gives up:** appends are serialised by a lock, which caps write throughput. The load test shows the chain still holds with 20 concurrent users. A real bank would also ship the log to storage outside the database.

## 7. Two API replicas

The API runs as two replicas behind the gateway.

- **Why:** it forces the design to be stateless (sessions are in PostgreSQL), and it lets the chaos test show that killing one replica does not interrupt customers.
- **Gives up:** the gateway looks up the replicas through Docker's DNS on each request, which is a little unusual but avoids restarting nginx when a replica changes.

## 8. The API stays up when the database is down

Liveness (`/api/health`) is separate from readiness (`/api/ready`). A database outage turns readiness off and makes chat answer 503 with a plain message. The process does not crash or restart.

- **Why:** restarting does not fix a database outage, and restarts add load while the database recovers. The chaos test checks that chat works again about 4 seconds after the database returns, with no restarts.

## 9. A fake model for tests, the real one for evaluation

End-to-end, load, and chaos tests use a small fake model server (`backend/fakellm`). The 15-case evaluation suite uses the real model.

- **Why:** a 7B model on a laptop is slow and varies from run to run. A flaky test is worse than none. The fake makes everything around the model measurable and repeatable.
- **Gives up:** load numbers say nothing about the model's speed. The model's quality is checked only by the evaluation suite, which is not in CI because CI has no model.

## 10. Tests that kill things on purpose

`make chaos` stops or crashes each dependency in turn and checks what a customer sees and how long recovery takes. Results are written to `docs/results/chaos.md`.

- **Finding that shaped the script:** Docker does not restart a container that was stopped with `docker kill`, because it counts that as a deliberate stop. A real crash does restart. The script crashes the process from inside the container to test the real behaviour.

## 11. Alerts tied to the service levels

Every alert in `alerts.yml` has a runbook entry, and the paging alerts match the targets in `docs/SLO.md`.

- **Why:** an alert nobody knows how to act on is noise. Writing the runbook entry forced a decision about what each alert means.
- **Gives up:** nothing sends the pages anywhere. Alertmanager is wired up, but there is no on-call system behind it.
