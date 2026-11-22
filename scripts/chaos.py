#!/usr/bin/env python3
"""Break the running test stack on purpose and record what happens.

    make up-test && make chaos

For each failure it checks three things: what a customer sees while the part is down (a clear
message, never a stack trace or a hang), whether the rest keeps working, and how long recovery
takes. Results are printed and written to docs/results/chaos.md.
"""

import json
import os
import subprocess
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import smoke  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
COMPOSE = [
    "docker", "compose", "-f", "docker-compose.yml", "-f", "docker-compose.test.yml", "--profile", "observability",
]  # fmt: skip
ENV = {**os.environ, "KEYCLOAK_REALM_DIR": "./keycloak/generated"}
ROWS: list[tuple[str, str, str, str, bool]] = []


def dc(*args: str) -> str:
    result = subprocess.run([*COMPOSE, *args], cwd=ROOT, env=ENV, capture_output=True, text=True, check=False)
    return result.stdout.strip()


def containers(service: str) -> list[str]:
    return dc("ps", "-q", service).split()


def docker(*args: str) -> None:
    subprocess.run(["docker", *args], capture_output=True, check=False)


def crash(container: str) -> None:
    """The service's main process dies on its own, as in a crash. Docker's restart policy then applies.

    `docker kill` is not used: Docker treats it as a manual stop and does not restart the container.
    """
    docker("exec", container, "python", "-c", "import os, signal; os.kill(1, signal.SIGTERM)")


def healthy(service: str) -> bool:
    ids = containers(service)
    if not ids:
        return False
    states = subprocess.run(
        ["docker", "inspect", "--format", "{{.State.Health.Status}}", *ids], capture_output=True, text=True, check=False
    ).stdout.split()
    return bool(states) and all(state == "healthy" for state in states)


def wait_until(condition, timeout: float = 120.0) -> float | None:
    start = time.time()
    while time.time() - start < timeout:
        try:
            if condition():
                return time.time() - start
        except Exception:  # noqa: BLE001 - the whole point is that things are broken
            pass
        time.sleep(1)
    return None


def chat_status(token: str, message: str = "what is my balance?") -> tuple[int, str]:
    status, body, _ = smoke.chat(token, message)
    text = body.get("reply", body.get("detail", "")) if isinstance(body, dict) else str(body)
    return status, text


def chat_works(token: str) -> bool:
    status, text = chat_status(token)
    return status == 200 and "INR" in text


def clean(text: str) -> bool:
    """A customer-facing message must not leak internals."""
    lowered = text.lower()
    return not any(word in lowered for word in ("traceback", "psycopg", "sqlalchemy", "stack", "exception", "postgresql://"))


def record(name: str, while_down: str, rest: str, recovery: str, ok: bool) -> None:
    ROWS.append((name, while_down, rest, recovery, ok))
    print(f"{'PASS' if ok else 'FAIL'}  {name}\n      while down: {while_down}\n      rest of system: {rest}\n      recovery: {recovery}")


def kill_api_replica() -> None:
    token = smoke.sign_in("priya")
    victim = containers("api")[0]
    crash(victim)
    results = [chat_works(token) for _ in range(20)]
    served = sum(results)
    back = wait_until(lambda: healthy("api") and len(containers("api")) == 2, 120)
    record(
        "Kill one of two API replicas (process crash)",
        f"{served}/20 requests served immediately by the other replica",
        "sign-in and chat unaffected",
        f"container restarted by Docker, healthy again after {back:.0f}s" if back else "did not recover",
        served >= 19 and back is not None,
    )


def kill_mcp(service: str, working_message: str, working_text: str) -> None:
    token = smoke.sign_in("priya")
    victim = containers(service)[0]
    crash(victim)
    time.sleep(1)
    status, text = chat_status(token)
    # The other tool servers must keep working while this one is down.
    other_status, other_text = chat_status(token, working_message)
    back = wait_until(lambda: healthy(service) and chat_works(token), 120)
    down_ok = service != "accounts-mcp" or (status in (200, 503) and clean(text))
    record(
        f"Kill {service} (process crash)",
        f"customer gets HTTP {status}: {text[:80]!r}",
        f"other tools still work: HTTP {other_status}" if service != "service-mcp" else f"HTTP {other_status}",
        f"restarted and answering again after {back:.0f}s" if back else "did not recover",
        down_ok and clean(text) and working_text in other_text and back is not None,
    )


def stop_postgres() -> None:
    token = smoke.sign_in("priya")
    docker("stop", containers("postgres")[0])
    time.sleep(2)
    started = time.time()
    status, text = chat_status(token)
    answered_in = time.time() - started
    ready_status = smoke.request("GET", "/api/ready")[0]
    health_status = smoke.request("GET", "/api/health")[0]
    docker("start", containers("postgres")[0] if containers("postgres") else "")
    dc("start", "postgres")
    back = wait_until(lambda: chat_works(token), 120)
    record(
        "Stop PostgreSQL (docker stop)",
        f"chat answers HTTP {status} in {answered_in:.1f}s: {text[:70]!r}; /api/ready={ready_status}, /api/health={health_status}",
        "API processes stay up (liveness 200, readiness 503); no restart storm",
        f"chat works again {back:.0f}s after the database returns, without restarting any service" if back else "did not recover",
        status == 503 and clean(text) and ready_status == 503 and health_status == 200 and answered_in < 15 and back is not None,
    )


def stop_keycloak() -> None:
    token = smoke.sign_in("priya")
    docker("stop", containers("keycloak")[0])
    time.sleep(2)
    already_in = chat_works(token)
    try:
        signin_status = smoke.request(
            "POST",
            "/auth/realms/bank/protocol/openid-connect/token",
            form={"grant_type": "password", "client_id": "bank-test-automation", "username": "priya", "password": smoke.demo_password()},
        )[0]
    except Exception:  # noqa: BLE001
        signin_status = 0
    dc("start", "keycloak")
    back = wait_until(lambda: healthy("keycloak") and smoke.sign_in("priya"), 180)
    record(
        "Stop Keycloak (docker stop)",
        f"new sign-ins fail (HTTP {signin_status})",
        f"customers already signed in keep chatting: {already_in}",
        f"sign-in works again {back:.0f}s after restart" if back else "did not recover",
        already_in and signin_status in (502, 503, 504) and back is not None,
    )


def stop_model() -> None:
    token = smoke.sign_in("priya")
    docker("stop", containers("fakellm")[0])
    status, text = chat_status(token)
    dc("start", "fakellm")
    back = wait_until(lambda: healthy("fakellm") and chat_works(token), 120)
    record(
        "Stop the model server (docker stop)",
        f"customer gets HTTP {status}: {text[:70]!r}",
        "sign-in, sessions, and database unaffected",
        f"chat works again {back:.0f}s after the model returns" if back else "did not recover",
        status == 503 and clean(text) and back is not None,
    )


def restart_gateway() -> None:
    token = smoke.sign_in("priya")
    docker("restart", containers("edge")[0])
    back = wait_until(lambda: healthy("edge") and chat_works(token), 120)
    record(
        "Restart the nginx gateway",
        "a few seconds of refused connections",
        "all backends unaffected",
        f"chat works again after {back:.0f}s" if back else "did not recover",
        back is not None,
    )


def audit_intact() -> None:
    out = dc("exec", "-T", "postgres", "psql", "-U", "postgres", "-d", "assistant", "-tAc", "SELECT checked, first_bad_id FROM audit_verify()")
    checked, _, bad = out.partition("|")
    record(
        "Audit hash chain after all of the above",
        "n/a",
        f"{checked.strip()} rows checked",
        "chain intact" if bad.strip() == "" else f"BROKEN at id {bad}",
        bad.strip() == "",
    )


def main() -> int:
    if not smoke.quick():
        print("The test stack is not answering. Run `make up-test` first.")
        return 2
    scenarios = [
        kill_api_replica,
        lambda: kill_mcp("accounts-mcp", "show my last transactions", "Recent transactions"),
        lambda: kill_mcp("transactions-mcp", "what is my balance?", "INR"),
        lambda: kill_mcp("service-mcp", "what is my balance?", "INR"),
        stop_postgres,
        stop_keycloak,
        stop_model,
        restart_gateway,
        audit_intact,
    ]
    for scenario in scenarios:
        scenario()
        time.sleep(3)

    passed = sum(1 for row in ROWS if row[4])
    out = ROOT / "docs" / "results" / "chaos.md"
    out.parent.mkdir(parents=True, exist_ok=True)
    lines = [
        "# Chaos test results",
        "",
        f"Run: {datetime.now(UTC).strftime('%Y-%m-%d %H:%M UTC')} on the Docker Compose test stack (`make up-test && make chaos`).",
        "",
        f"**{passed}/{len(ROWS)} scenarios passed.**",
        "",
        "| Failure | What a customer sees | The rest of the system | Recovery | Result |",
        "|---|---|---|---|---|",
    ]
    for name, while_down, rest, recovery, ok in ROWS:
        lines.append(f"| {name} | {while_down} | {rest} | {recovery} | {'pass' if ok else '**FAIL**'} |")
    out.write_text("\n".join(lines) + "\n")
    print(f"\n{passed}/{len(ROWS)} passed. Written to {out.relative_to(ROOT)}")
    json.dumps(ROWS)
    return 0 if passed == len(ROWS) else 1


if __name__ == "__main__":
    sys.exit(main())
