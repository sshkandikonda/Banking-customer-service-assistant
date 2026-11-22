# Chaos test results

Run: 2026-11-22 04:55 UTC on the Docker Compose test stack (`make up-test && make chaos`).

**9/9 scenarios passed.**

| Failure | What a customer sees | The rest of the system | Recovery | Result |
|---|---|---|---|---|
| Kill one of two API replicas (process crash) | 20/20 requests served immediately by the other replica | sign-in and chat unaffected | container restarted by Docker, healthy again after 0s | pass |
| Kill accounts-mcp (process crash) | customer gets HTTP 503: 'Bank services are unavailable right now. Try again shortly.' | other tools still work: HTTP 200 | restarted and answering again after 5s | pass |
| Kill transactions-mcp (process crash) | customer gets HTTP 200: 'Your balance: acc_1 (savings) INR 84250.75.' | other tools still work: HTTP 200 | restarted and answering again after 4s | pass |
| Kill service-mcp (process crash) | customer gets HTTP 200: 'Your balance: acc_1 (savings) INR 84250.75.' | HTTP 200 | restarted and answering again after 4s | pass |
| Stop PostgreSQL (docker stop) | chat answers HTTP 503 in 0.0s: 'The assistant is unavailable right now. Try again shortly.'; /api/ready=503, /api/health=200 | API processes stay up (liveness 200, readiness 503); no restart storm | chat works again 4s after the database returns, without restarting any service | pass |
| Stop Keycloak (docker stop) | new sign-ins fail (HTTP 504) | customers already signed in keep chatting: True | sign-in works again 11s after restart | pass |
| Stop the model server (docker stop) | customer gets HTTP 503: 'The assistant is unavailable right now. Try again shortly.' | sign-in, sessions, and database unaffected | chat works again 7s after the model returns | pass |
| Restart the nginx gateway | a few seconds of refused connections | all backends unaffected | chat works again after 11s | pass |
| Audit hash chain after all of the above | n/a | 4024 rows checked | chain intact | pass |
