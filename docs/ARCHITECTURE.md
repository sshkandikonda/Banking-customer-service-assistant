# Agentic AI – Banking Customer Service: Architecture

The design is built one step at a time. Each step adds a single box or boundary. Names below match the architecture diagrams. The learning build uses only free tools: Python for the back end, React for the front end, FastAPI, and a local Ollama model (`qwen2.5:7b`). [COURSE.md](COURSE.md) is the reference for the React and Python concepts each step needs.

Business problem this system is for: about 4.2 lakh calls a month, 65% of them three questions (balance, a debit on the account, cheque book). Netbanking can already do these, but it takes fourteen screens, so customers call. Average handling time is four minutes.

**Build status**


| Status       | Steps                                         |
| ------------ | --------------------------------------------- |
| Completed    | 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14 |
| In progress  | None                                          |
| Yet to start | None                                          |

Steps 10, 11, and 14 still use lab stand-ins for parts a real bank would already run (the third-party model, the model-based checks in CI, and a managed WAF). Each step below says what the stand-in is.

After the 14 steps, the system was taken through a second pass to run like a production deployment: a real database, a real identity provider, HTTPS, dashboards and alerts, a CI pipeline with an end-to-end stack, load and failure tests, backups, and an image scan. That pass is described in [Beyond the 14 steps](#beyond-the-14-steps-running-it-like-production) at the end, and the evidence is in [results/verification.md](results/verification.md).


---



## Step 1: A Simple Demo

**Status: Completed.** The API is `backend/app/main.py` (`POST /api/chat`). The model client is `backend/app/llm.py`, calling Ollama with `qwen2.5:7b`. Everything runs with Docker Compose.

```mermaid
flowchart LR
    UI[User Interface<br/>chat] --> API[API] --> Agent[Agent] --> LLM[LLM]
```



Three boxes, plus the API in front of the agent:

- **User Interface (chat)** is what the customer types into.
- **API** is the only door into the system. The UI never talks to the agent or the LLM directly.
- **Agent** decides what to say.
- **LLM** generates the language.

This can chat. It cannot see an account, it does not know who is talking, and it forgets the conversation when the process restarts.

---



## Step 2: Bank APIs as tools

**Status: Completed.** The bank's internal APIs are `backend/bank/store.py`, over PostgreSQL. `backend/data/bank.json` is only the seed for the three demo customers. The tool loop is `backend/app/agents/subagent.py`. The agent removes `customer_id` from every tool schema and adds the signed-in customer's id itself, so the model never chooses whose data is read. Every write previews first (`confirm=false`).

```mermaid
flowchart TB
    UI[User Interface<br/>chat] --> API[API] --> Agent[Agent] --> LLM[LLM]
    Agent --> Tools[Bank's Internal APIs as Tools]
    Tools --> T1[Balance Enquiry]
    Tools --> T2[Transaction Details]
    Tools --> T3[Statement Request]
    Tools --> T4[Change of Address]
    Tools --> T5[Cheque book request]
    Tools --> T6[KYC update]
```



The agent can now call the bank's existing internal APIs as tools:


| Tool                | What it answers               |
| ------------------- | ----------------------------- |
| Balance Enquiry     | "What's my balance?"          |
| Transaction Details | "What was this debit?"        |
| Statement Request   | "Send me a statement."        |
| Change of Address   | Update the registered address |
| Cheque book request | "Send me a cheque book."      |
| KYC update          | Update KYC details            |


One agent holds every tool, including writes (address, cheque book, KYC). A mistake or a bad prompt can reach any of them.

---



## Step 3: Domain sub-agents, each with only its tools

**Status: Completed.** `build_coordinator` in `backend/app/agents/coordinator.py` creates the three sub-agents. `AGENT_TOOLS` in `backend/app/authz.py` is the tool list for each one.

```mermaid
flowchart TB
    UI[User Interface<br/>chat] --> API[API] --> Agent[Agent] --> LLM[LLM]
    Agent --> ACC[Accounts Agent]
    Agent --> TXN[Transaction Agent]
    Agent --> SVC[Service Agent]
    ACC --> A1[Balance Enquiry]
    TXN --> B1[Transaction Details]
    TXN --> B2[Statement Request]
    SVC --> C1[Change of Address]
    SVC --> C2[Cheque book request]
    SVC --> C3[KYC update]
```



The single agent is split by domain. A sub-agent is given only the tools for its domain:


| Sub-agent         | Tools                                              |
| ----------------- | -------------------------------------------------- |
| Accounts Agent    | Balance Enquiry                                    |
| Transaction Agent | Transaction Details, Statement Request             |
| Service Agent     | Change of Address, Cheque book request, KYC update |


The Transaction Agent cannot change an address or order a cheque book, because those tools are not on it. The parent Agent still owns the LLM call.

---



## Step 4: Coordinator Agent

**Status: Completed.** `Coordinator` in `backend/app/agents/coordinator.py` routes each message to zero or more sub-agents and joins their replies. An agent with nothing to add answers `SKIP` and is left out. A plain "yes" goes back to the agent that asked for confirmation.

A question like *"Get me my balance along with the last 5 transactions"* needs the Accounts Agent and the Transaction Agent in the same turn. Something has to decide who answers, call both, and merge the replies.

```mermaid
flowchart TB
    UI[User Interface<br/>chat] --> API[API]
    subgraph agents [ ]
        API --> COORD[Coordinator Agent]
        COORD --> ACC[Accounts Agent]
        COORD --> TXN[Transaction Agent]
        COORD --> SVC[Service Agent]
    end
    COORD --> LLM[LLM]
    ACC --> A1[Balance Enquiry]
    TXN --> B1[Transaction Details]
    TXN --> B2[Statement Request]
    SVC --> C1[Change of Address]
    SVC --> C2[Cheque book request]
    SVC --> C3[KYC update]
```



The **Coordinator Agent** replaces the single parent agent:

- It reads the question, picks one or more sub-agents, and combines their results into one reply.
- It holds no banking tools itself.
- Sub-agents stay limited to the tools from Step 3.
- The LLM sits beside the coordinator and is shared by this group.

---



## Step 5: MCP servers (loosely coupled tools)

**Status: Completed.** `backend/mcp_servers/` has three servers (`accounts`, `transactions`, `service`) using the MCP 2.x SDK over streamable HTTP. Each runs in its own container, and the agent side is `backend/app/agents/tool_client.py`.

```mermaid
flowchart TB
    UI[User Interface<br/>chat] --> API[API] --> COORD[Coordinator Agent]
    COORD --> ACC[Accounts Agent]
    COORD --> TXN[Transaction Agent]
    COORD --> SVC[Service Agent]
    COORD --> LLM[LLM]
    ACC --> MCPA[Accounts MCP Server]
    TXN --> MCPT[Transactions MCP Server]
    SVC --> MCPS[Service MCP Server]
    MCPA --> A1[Balance Enquiry]
    MCPT --> B1[Transaction Details]
    MCPT --> B2[Statement Request]
    MCPS --> C1[Change of Address]
    MCPS --> C2[Cheque book request]
    MCPS --> C3[KYC update]
```



Each sub-agent stops calling bank APIs directly. It calls its own **MCP server**, and the MCP server exposes the tools:


| MCP server              | Tools behind it                                    |
| ----------------------- | -------------------------------------------------- |
| Accounts MCP Server     | Balance Enquiry                                    |
| Transactions MCP Server | Transaction Details, Statement Request             |
| Service MCP Server      | Change of Address, Cheque book request, KYC update |


Agents and bank APIs can now change on their own. A new tool is added on the MCP server. The agent only sees the tool schema. Any agent framework that speaks MCP can reuse these servers.

---



## Step 6: Authentication

**Status: Completed.** Keycloak (a real OpenID Connect server, realm in `keycloak/realm-bank.json`) signs customers in with the authorization code flow and PKCE, and issues RS256 tokens that last 5 minutes. `backend/app/auth.py` checks the signature against Keycloak's published keys, plus issuer, audience, and expiry, and rejects HS256 and `alg: none` tokens. The browser keeps the token in memory only. Keycloak also provides brute-force lockout and single sign-on. The three demo customers are seeded users; a real bank would point the API at its own provider.

```mermaid
flowchart TB
    UI[User Interface<br/>chat] --> IDP[Authentication<br/>Bank's identity provider]
    UI --> API[API] --> COORD[Coordinator Agent]
    COORD --> ACC[Accounts Agent]
    COORD --> TXN[Transaction Agent]
    COORD --> SVC[Service Agent]
    COORD --> LLM[LLM]
    ACC --> MCPA[Accounts MCP Server]
    TXN --> MCPT[Transactions MCP Server]
    SVC --> MCPS[Service MCP Server]
```



**Authentication answers "who is this?"**

The chat UI authenticates with the **bank's existing identity provider** before the API will accept a conversation. The API then knows the customer id from a verified login, not from anything the customer typed to the bot.

---



## Step 7: Authorisation

**Status: Completed.** `backend/app/authz.py` denies anything not listed. The credit-limit tool needs the `credit_limit_increase` entitlement from the token. A customer without it never sees the tool, and a call to it is refused.

```mermaid
flowchart TB
    UI[User Interface<br/>chat] --> IDP[Authentication<br/>Bank's identity provider]
    UI --> API[API]
    AUTHZ[Authorisation] --- COORD
    API --> COORD[Coordinator Agent]
    COORD --> ACC[Accounts Agent]
    COORD --> TXN[Transaction Agent]
    COORD --> SVC[Service Agent]
    COORD --> LLM[LLM]
    ACC --> MCPA[Accounts MCP Server]
    TXN --> MCPT[Transactions MCP Server]
    SVC --> MCPS[Service MCP Server]
    MCPS --> LIMIT[Increase credit card limit]
```



**Authorisation answers "what is this person allowed to do?"** It is a separate box from authentication, and it sits on the coordinator boundary.

Being logged in is not enough. The authorisation check decides which agent and which tool this customer may use. The diagram adds **Increase credit card limit** on the service side here: it is a higher-risk tool than a balance enquiry, so it needs its own permission even for an authenticated customer.

Authentication and authorisation stay separate because a real, logged-in customer can still ask for an account or an action that is not theirs.

---



## Step 8: Session management

**Status: Completed.** `SessionStore` in `backend/app/sessions.py` keeps sessions in the PostgreSQL `sessions` table, so both API replicas see the same conversation. Each session belongs to one customer and expires after 15 idle minutes or when the login token expires.

```mermaid
flowchart TB
    UI[User Interface<br/>chat] --> IDP[Authentication<br/>Bank's identity provider]
    UI --> API[API] --> COORD[Coordinator Agent]
    AUTHZ[Authorisation] --- COORD
    COORD --> ACC[Accounts Agent]
    COORD --> TXN[Transaction Agent]
    COORD --> SVC[Service Agent]
    COORD --> LLM[LLM]
    LLM --> SS[(Session Store)]
    COORD --- SS
    SS --- H1[Conversation History]
    SS --- H2[Inter-agent shared state]
```



The **Session Store** is shared by the LLM path and the agents. It holds two different things:

- **Conversation history** so a follow-up ("and the one before that?") still makes sense.
- **Inter-agent shared state** so the Accounts Agent and the Transaction Agent can work on the same turn. Example: the customer said "my savings account"; both agents read that fact instead of asking again.

The coordinator writes shared facts. A sub-agent reads only the slice it needs.

---



## Step 9: The session that stored the card number

**Status: Completed.** `SessionPolicy` in `backend/app/sessions.py` is the only writer. It masks text with `mask()` from `backend/app/redaction.py`, keeps only the allowed state keys, and encrypts the record with Fernet. Each sub-agent declares the keys it `reads`.

Step 8 made the bot remember. It also made a second copy of customer data. There is no diagram for this step. It is the gap between the session store and the rule that a card number must not leave the bank.

A customer asks about a debit and pastes the full card number so the agent can find the right transaction. The coordinator writes that turn into **conversation history**. On the next message the whole history goes back to the LLM. The card number is now in the session store, and it is sent again on every later turn.

Inter-agent shared state has the same problem. If the Transaction Agent writes the raw narration into the shared store, the Service Agent can read it on a later turn even though it has no transaction tools.

```mermaid
flowchart TB
    COORD[Coordinator Agent] --> GATE[Session write policy]
    ACC[Accounts Agent] --> GATE
    TXN[Transaction Agent] --> GATE
    SVC[Service Agent] --> GATE
    GATE --> SS[(Session Store)]
    SS --> H1[Conversation history<br/>masked]
    SS --> H2[Shared state<br/>allowed keys only]
    SS --> LLM[LLM]
```



What the write policy allows:


| Stored                                                  | Not stored                  |
| ------------------------------------------------------- | --------------------------- |
| Opaque account ref (`acc_1`)                            | Full card number, CVV, OTP  |
| Which account the customer picked                       | Full account number         |
| Last few masked transactions the customer was shown     | Raw tool payloads           |
| Pending action, such as "cheque book not yet confirmed" | Another agent's full result |


Rules:

- Mask before write. A card number that arrives in a user message or a tool result is replaced before it lands in the session.
- Shared state is a fixed set of keys. A sub-agent reads its own view, not the whole store.
- The session is encrypted, and it expires on the idle and absolute timeouts from the login session.
- The LLM still sees balances, names, and masked history, because it needs them to answer. Keeping the card number out of the store does not decide which model is allowed to see the rest. That is Step 10.

---



## Step 10: The card number that shouldn't leave the bank

**Status: Completed (local stand-in for the third-party model).** The coordinator's routing call goes through `RedactingClient` in `backend/app/llm.py`, which strips names, amounts, emails, references, and card and account numbers, and refuses tools. Sub-agents use the self-hosted Ollama. Unless `THIRD_PARTY_LLM_URL` points at a real OpenAI-compatible service, the same Ollama stands in for the third-party model, and the redaction still runs.

```mermaid
flowchart TB
    UI[User Interface<br/>chat] --> IDP[Authentication<br/>Bank's identity provider]
    UI --> API[API]
    API --> RED[PII Redaction]
    API --> COORD[Coordinator Agent]
    AUTHZ[Authorisation] --- COORD
    COORD --> ACC[Accounts Agent]
    COORD --> TXN[Transaction Agent]
    COORD --> SVC[Service Agent]
    RED --> PRIV[Self Hosted LLM]
    RED --> EXT[Third-party LLM]
    COORD --> PRIV
    COORD --> SS[(Session Store)]
    SS --- H1[Conversation History]
    SS --- H2[Inter-agent shared state]
```



The single LLM box splits in two:

- **Self Hosted LLM** runs inside the bank. Anything with a card number, account number, balance, or name goes here.
- **Third-party LLM** is outside the bank. It is only reached after **PII Redaction**, which strips or replaces those values.

PII redaction sits on the path out of the API toward the models. A card number in a question or in tool output is removed before a third-party model can see it.

---



## Step 11: Agent Evaluation Suite

**Status: Completed (run offline, not in the request path).** `backend/evals/` has 15 cases, including red-team ones, run against the real model and MCP servers on a throwaway local PostgreSQL that is reset to the three demo customers before every case (`make test-db`, then `make eval`). A pass rate below `EVAL_THRESHOLD` (85%) exits non-zero. It is not in GitHub Actions, because CI has no model to run against. The end-to-end and load tests use a fake model, so this suite is the only check of the real model's behaviour.

```mermaid
flowchart TB
    API[API] --> RED[PII Redaction]
    RED --> EVAL[Agent Evaluation Suite]
    EVAL --> PRIV[Self Hosted LLM]
    EVAL --> EXT[Third-party LLM]
    COORD[Coordinator Agent] --> ACC[Accounts Agent]
    COORD --> TXN[Transaction Agent]
    COORD --> SVC[Service Agent]
    COORD --> EVAL
```



The **Agent Evaluation Suite** sits on the path between the agents and the LLMs (after PII redaction).

It checks a change to a prompt, a model, or a tool before that change serves customers. Typical checks:

- The coordinator picked the right sub-agent, including the two-agent case from Step 4.
- The sub-agent called the right tool with the right arguments.
- Amounts and dates in the reply match the tool result.
- A red-team set (prompt injection, asking for another customer's account) still fails closed.

A drop past the threshold blocks the release.

---



## Step 12: Where did my system go wrong?

**Status: Completed.** `backend/app/observability.py` writes one JSON log line per agent, model, and tool call with a trace id, and never logs message text. Each service serves Prometheus metrics (agent, tool, token and request counters, CPU, memory, disk). `make up-obs` adds Prometheus, Grafana (the "Banking assistant" dashboard), Jaeger for distributed traces across the API, tool servers and database through OpenTelemetry, and Alertmanager with the rules in `observability/prometheus/alerts.yml`. The same trace id appears in the logs, the trace, and the audit log. Alerts map to [SLO.md](SLO.md) and each has an entry in [RUNBOOK.md](RUNBOOK.md). Nothing pages a person, because no on-call system is connected.

```mermaid
flowchart LR
    OBS1[Observability<br/>Prompts, Agent calls, Tool calls]
    OBS2[Observability<br/>CPU, Memory, Disk utilisation]
    COORD[Coordinator Agent] --- OBS1
    COORD --- OBS2
    ACC[Accounts Agent] --- OBS1
    TXN[Transaction Agent] --- OBS1
    SVC[Service Agent] --- OBS1
```



**Observability** is two boxes, both attached to the agent group:


| Box                              | What it records                                                                |
| -------------------------------- | ------------------------------------------------------------------------------ |
| Prompts, agent calls, tool calls | Which agent ran, which prompt version, which MCP tool, what the model returned |
| CPU, memory, disk utilisation    | Whether the process itself is unhealthy                                        |


When a customer gets a wrong balance or a stuck turn, the first box shows the agent path. The second shows whether the host was out of memory or disk while it happened.

---



## Step 13: A bill that tripled

**Status: Completed.** `CostTracker` in `backend/app/cost.py` counts model steps, tool calls, and tokens per turn and per conversation, attributed to each agent and MCP server. It stops the turn at the caps set in `backend/app/config.py`.

```mermaid
flowchart LR
    COST[Cost Tracker] --- COORD[Coordinator Agent]
    COST --- MCPA[Accounts MCP Server]
    COST --- MCPT[Transactions MCP Server]
    COST --- MCPS[Service MCP Server]
```



The **Cost Tracker** watches the coordinator and the three MCP servers.

A bill triples when an agent loops: the same tool is called again and again, or the coordinator keeps delegating without finishing. The tracker attributes tokens and tool calls per conversation, per agent, and per MCP server, and it enforces a cap (max steps, max tool calls, max tokens) so a loop stops instead of running until the invoice does.

---



## Step 14: Edge layer security

**Status: Completed (nginx stand-in for a managed WAF).** Caddy (`caddy/Caddyfile`) terminates HTTPS on port 8443 with its own local certificate authority and redirects plain HTTP. Behind it, nginx (`edge/nginx.conf.template`) is the only other public layer. It serves the React build, rate-limits `/api` and Keycloak's sign-in endpoints, caps body size and timeouts, blocks simple attack patterns, sets security headers, and returns 404 for `/metrics` and Keycloak's admin console. A real deployment would put a managed WAF, DDoS protection, and API gateway in front of it. The stand-in's filter is a handful of rules, and its only flood protection is rate limiting.

```mermaid
flowchart TB
    UI[User Interface<br/>chat] --> EDGE[Edge Layer<br/>WAF, DDoS, Rate Limits, API Gateway]
    UI --> IDP[Authentication<br/>Bank's identity provider]
    EDGE --> API[API]
    API --> COORD[Coordinator Agent]
```



The **Edge Layer** stands between the chat UI and the API:

- **WAF** filters obvious malicious requests before they reach the agent.
- **DDoS protection** absorbs traffic that would otherwise drown the API.
- **Rate limits** cap how often one customer or one client can call.
- **API Gateway** is the managed front door: TLS, routing, and request size limits.

Authentication still happens with the bank's identity provider. The edge layer does not replace it. It keeps untrusted internet traffic from hitting the coordinator directly.

---



## How the steps stack

Steps 1–8 and 10–14 follow the diagrams. Step 9 is the missing number: it is filled in here, not taken from a diagram.


| Step | Status       | What was added                                  | Why                                                     |
| ---- | ------------ | ----------------------------------------------- | ------------------------------------------------------- |
| 1    | Completed    | UI → API → Agent → LLM                          | A chat demo, run with Docker Compose                    |
| 2    | Completed    | Bank internal APIs as tools on one agent        | The bot can answer with the fake bank's data            |
| 3    | Completed    | Accounts, Transaction, and Service agents       | Each agent only gets its own tools                      |
| 4    | Completed    | Coordinator Agent                               | One question can need more than one agent               |
| 5    | Completed    | Accounts, Transactions, and Service MCP servers | Agents and bank APIs change independently               |
| 6    | Completed    | Keycloak, OIDC with PKCE, RS256 tokens          | Know who is talking                                     |
| 7    | Completed    | Authorisation                                   | Know what that person may do                            |
| 8    | Completed    | Session store                                   | Conversation history and inter-agent shared state       |
| 9    | Completed    | Session write policy                            | The store must not keep a raw card number and replay it |
| 10   | Completed (stand-in) | PII redaction, self-hosted LLM, third-party LLM | A card number does not leave the bank           |
| 11   | Completed (offline) | Agent Evaluation Suite                   | Catch a bad prompt or model before release              |
| 12   | Completed    | Observability, dashboards, traces, alerts, audit log | Trace agent behaviour and host health              |
| 13   | Completed    | Cost Tracker                                    | Stop a loop from tripling the bill                      |
| 14   | Completed (stand-in) | Edge layer: Caddy TLS plus nginx        | WAF, DDoS, rate limits, API gateway in front of the API |



---



## Beyond the 14 steps: running it like production

The 14 steps design the agent system. A system that is only a design is not shown to work, so a second pass built the parts around it that a bank would expect, and tested each one. All of it uses free tools on one machine. [DECISIONS.md](DECISIONS.md) explains the choices, and [results/verification.md](results/verification.md) holds the evidence.

### What runs

```mermaid
flowchart TB
    B[Browser<br/>React app] -->|HTTPS 8443| CADDY[Caddy<br/>TLS, local CA]
    CADDY --> EDGE[nginx gateway<br/>rate limits, request filter, headers]
    EDGE -->|/auth| KC[Keycloak<br/>OIDC, PKCE, RS256]
    EDGE -->|/api| API1[API replica 1]
    EDGE -->|/api| API2[API replica 2]
    API1 & API2 --> LLM[Ollama<br/>self-hosted model]
    API1 & API2 --> ACC[accounts MCP]
    API1 & API2 --> TXN[transactions MCP]
    API1 & API2 --> SVC[service MCP]
    ACC & TXN & SVC --> PG[(PostgreSQL<br/>bank data, sessions,<br/>hash-chained audit log)]
    API1 & API2 --> PG
    KC --> PG
    PROM[Prometheus] -.scrapes.-> API1 & API2 & ACC & TXN & SVC & KC & EDGE & PG
    PROM --> GRAF[Grafana dashboard]
    PROM --> AM[Alertmanager]
    API1 & API2 & ACC & TXN & SVC -.traces.-> JAE[Jaeger]
```

| Concern | What was built | Where |
|---|---|---|
| Data | PostgreSQL with Alembic migrations, a seed for three demo customers, one database role per service with minimum grants, an append-only hash-chained audit log | `backend/db/`, `backend/migrations/` |
| Identity | Keycloak realm, authorization code with PKCE, brute-force lockout, 5-minute tokens | `keycloak/realm-bank.json`, `frontend/src/auth.js` |
| Network | HTTPS everywhere, four Docker networks (public, internal with no internet route, a separate one for services that must reach the internet, and monitoring on localhost), only the gateway published | `docker-compose.yml`, `caddy/`, `edge/` |
| Container hardening | Non-root application containers, read-only filesystems, capabilities dropped, memory and process limits, health checks, pinned images | `docker-compose.yml`, Dockerfiles |
| Availability | Two API replicas, liveness separate from readiness, dependency failures give a plain 503 and recover on their own | `backend/app/main.py`, chaos results |
| Observability | JSON logs, Prometheus metrics, Grafana dashboard, OpenTelemetry traces through the database, 13 alert rules | `observability/` |
| Operations | Backup and restore scripts, a runbook entry for every alert, service levels | `scripts/`, [RUNBOOK.md](RUNBOOK.md), [SLO.md](SLO.md) |
| Security review | Threat model with each control tied to a test, image and dependency scanning | [THREAT_MODEL.md](THREAT_MODEL.md), `scripts/scan.sh` |

### How a change is checked

```mermaid
flowchart LR
    PR[Pull request] --> A[backend: ruff, bandit,<br/>pip-audit, 85 tests on PostgreSQL]
    PR --> B[frontend: unit tests,<br/>build, npm audit]
    PR --> C[images: build,<br/>Trivy scan]
    A & B --> D[full stack in Docker:<br/>smoke, Playwright browser tests,<br/>k6 load test, audit chain check]
    E[make chaos<br/>kill things on purpose] -.by hand.-> R[docs/results]
    F[make eval<br/>real model, 15 cases] -.by hand.-> R
```

The last two run by hand: chaos because it takes minutes and stops containers, evaluation because CI has no model.
