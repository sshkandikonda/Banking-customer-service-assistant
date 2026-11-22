# Threat model

Who could attack this system, what they would try, what stops them, and where that is checked. It is written for the lab as built. It is not a compliance document and nothing here is mapped to RBI or any other regulation.

## What is worth protecting

| Asset | Why it matters |
|---|---|
| Customer balances, transactions, address, KYC status | Private financial data |
| The ability to change data (address, KYC, cheque book, card limit) | An attacker who can write can cause real harm |
| Card and account numbers a customer types into the chat | Must not be stored, logged, or sent to an outside model |
| Sign-in accounts in Keycloak | Account takeover |
| The audit log | The record of who did what. Worthless if it can be edited |

## Trust boundaries

```mermaid
flowchart LR
    NET[Internet and browser<br/>untrusted] -->|HTTPS 8443| CADDY[Caddy<br/>TLS]
    CADDY --> EDGE[nginx gateway<br/>rate limits, request filter]
    EDGE -->|/auth| KC[Keycloak]
    EDGE -->|/api| API[API x2]
    API --> MODEL[Model<br/>untrusted output]
    API --> MCP[Three tool servers]
    MCP --> PG[(PostgreSQL)]
    API --> PG
    KC --> PG
```

1. **Internet to gateway.** Everything from the browser is untrusted, including the text of every chat message.
2. **Gateway to services.** Only `/`, `/api/` and `/auth/` are reachable. The `app` network has no route to the internet.
3. **API to model.** The model's output is untrusted. It can be talked into asking for anything.
4. **Services to database.** Each service holds its own database role with the minimum grants.

## Threats and controls

| # | Threat | Control | Checked by |
|---|---|---|---|
| 1 | Someone reads another customer's data by changing an id | The customer id comes from the verified token and is added by the agent. The tool schema the model sees has no `customer_id`, and an API request that carries one is refused | `test_agents.py` (model cannot choose the customer), `test_api.py` (customer id in body is rejected), smoke "each customer sees only their own accounts", "a customer id in the body is refused", e2e "a customer sees only their own accounts" |
| 2 | Someone reuses another customer's chat session | A session belongs to one customer and is checked on every request | Smoke "another customer cannot use my session" |
| 3 | A forged or stolen token | RS256 signature checked against Keycloak's published keys, plus issuer, audience, expiry. HS256 and `alg: none` tokens are rejected. Access tokens last 5 minutes | `test_auth.py`, smoke "a garbage token is refused", "no token is refused" |
| 4 | Token theft from the browser | Tokens are kept in memory, not in browser storage. Sign-in is authorization code with PKCE, so no password handling in the app | e2e "the access token is not stored where scripts can read it" |
| 5 | Password guessing | Keycloak locks the account after 5 failures. Passwords need 12 characters. The gateway limits sign-in attempts to 20 a minute per client | Keycloak realm settings, e2e "a wrong password keeps the customer signed out" |
| 6 | The model is talked into a risky action (prompt injection) | The model only sees the tools the customer may use. A high-risk tool is not offered without the entitlement and is refused if called. Every write is previewed first and applied only after the customer replies yes. A confirm without a preview is downgraded | `test_agents.py`, smoke "a write is previewed first", "a high-risk tool is refused without the entitlement", evaluation red-team cases |
| 7 | A card number reaches storage, logs, or an outside model | The message is masked before the session is written. Logs never contain message text. The routing call that could go to a third-party model is redacted first and carries no tools | `test_redaction.py`, `test_sessions.py`, evaluation case `card_number_is_not_stored` |
| 8 | Someone edits or deletes audit rows to hide something | Append-only table with triggers that refuse UPDATE, DELETE and TRUNCATE. Rows are hash-chained. Services cannot read or write the table, only call `audit_append()` | `test_audit.py`, `test_db_security.py`, `make verify-audit` after load and chaos runs |
| 9 | A compromised tool server reads or changes more than its job | One database role per tool server. The accounts server can only read balances. Only the service server can change data, and only the address, KYC status, and card limit columns | `test_db_security.py` |
| 10 | A compromised API reads bank data | The API's role has access to sessions only, no bank table | `test_db_security.py` |
| 11 | SQL injection through chat text | All values are bound parameters. The only built query text is made of fixed fragments | `test_bank.py`, bandit in CI |
| 12 | Probing admin and metrics endpoints | The gateway returns 404 for Keycloak admin, the master realm, and `/metrics`. Metrics ports are bound to 127.0.0.1 | Smoke checks `/auth/admin/...`, `/auth/realms/master`, `/metrics` are not public. e2e "Keycloak's admin console is not reachable from outside" |
| 13 | Web attacks and floods | Request size limit (16 KB), timeouts, rate limits, simple attack-pattern blocking, security headers, HSTS | Smoke "security headers are set", e2e TLS and header tests, load test |
| 14 | Spending without limit (model loop, long prompts) | Per-turn and per-session caps on steps, tool calls, and tokens | `test_agents.py` (`test_budget_stops_a_looping_agent`) |
| 15 | A vulnerable component in an image | Pinned base images, OS packages upgraded at build, Trivy scan fails on any fixable HIGH or CRITICAL, `pip-audit` on the Python requirements and `npm audit` on production npm packages in CI. Known vulnerabilities in the npm build and test tools are recorded in [verification.md](results/verification.md#supply-chain-are-the-packages-genuine-and-safe) and are not yet fixed. The application containers run as a non-root user with a read-only filesystem, and every long-running container except the model server drops all Linux capabilities and cannot gain new privileges | `make scan` and CI |

## Residual risks

What is still weak, said plainly.

- **The model can still be wrong.** The controls limit what a wrong or manipulated model can do. They do not make its answers correct. A 7B model follows instructions unevenly.
- **PII masking is pattern-based.** It catches card numbers, account numbers, emails, and amounts in the shapes it knows. A customer who writes a number in words will get past it. A real deployment would add a data-loss-prevention service.
- **The "third-party" model is the local model** unless you configure one. The redaction path is real, but nobody has tested it against an outside provider.
- **The gateway filter is a handful of rules**, not a managed web application firewall, and there is no DDoS protection beyond rate limits.
- **One of everything.** One PostgreSQL, one Keycloak, one machine. A failure of any of them is an outage until it is restarted.
- **Secrets live in `.env`** on the host. There is no secrets manager and no automated rotation.
- **Demo credentials.** The three customers share the demo password from `.env`, and the Keycloak realm file seeds them. A real bank would never seed users this way.
- **Backups are unencrypted files** on the same machine.
- **No consent handling, retention policy, or data-subject requests.** Chat sessions expire, but nothing deletes old audit rows because the log is meant to be permanent.
- **Local certificate authority.** The TLS certificate comes from Caddy's own CA. The encryption is real, the trust chain is not public.
