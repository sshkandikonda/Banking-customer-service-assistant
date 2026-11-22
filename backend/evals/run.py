"""Agent Evaluation Suite (Step 11).

Runs every case in cases.json through the real coordinator, the real MCP
servers (in-process, on a throwaway local PostgreSQL that is reset to the
three demo customers before every case), and the real models. A pass rate
below EVAL_THRESHOLD exits with status 1, which blocks a release that
changed a prompt, a model, or a tool.

    make test-db                      # once: the throwaway PostgreSQL on port 55432
    python -m evals.run
    python -m evals.run --case balance_single_account

It refuses to run against a database that is not on this machine, because the
reset deletes customer rows.
"""

import argparse
import asyncio
import json
import os
import sys
import time
from pathlib import Path
from urllib.parse import urlparse

import psycopg

from app.agents.context import TurnContext
from app.agents.coordinator import build_coordinator
from app.agents.prompts import PROMPT_VERSION
from app.auth import Identity
from app.authz import Authorizer
from app.config import get_settings
from app.cost import CostTracker, Limits
from app.redaction import mask
from app.sessions import Session, SessionPolicy
from db import seed
from db.bootstrap import bootstrap
from db.migrate import upgrade
from db.pool import close_pools
from mcp_servers import accounts, service, transactions

CASES_PATH = Path(__file__).with_name("cases.json")
USERS_PATH = Path(__file__).resolve().with_name("users.json")

# The same throwaway database `make test-db` starts and the unit tests use. Values are test-only.
TEST_DB_PORT = os.environ.get("TEST_PG_PORT", "55432")
TEST_PASSWORDS = {
    "OWNER_DB_PASSWORD": "owner-password-0123456789",
    "ACCOUNTS_DB_PASSWORD": "accounts-password-0123456789",
    "TRANSACTIONS_DB_PASSWORD": "transactions-password-0123456789",
    "SERVICE_DB_PASSWORD": "service-password-0123456789",
    "API_DB_PASSWORD": "api-password-0123456789",
    "KEYCLOAK_DB_PASSWORD": "keycloak-password-0123456789",
    "METRICS_DB_PASSWORD": "metrics-password-0123456789",
}


def prepare_database() -> str:
    """Point the in-process tool servers at the local throwaway database and bring its schema up to date."""
    for name, value in TEST_PASSWORDS.items():
        os.environ.setdefault(name, value)
    os.environ.setdefault("DATABASE_ADMIN_URL", f"postgresql://postgres:devadminpassword123@localhost:{TEST_DB_PORT}/postgres")
    os.environ.setdefault(
        "DATABASE_OWNER_URL", f"postgresql://assistant_owner:{TEST_PASSWORDS['OWNER_DB_PASSWORD']}@localhost:{TEST_DB_PORT}/assistant"
    )
    # All three tool servers run in this one process, so they share the owner role here.
    os.environ["BANK_DATABASE_URL"] = os.environ["DATABASE_OWNER_URL"]
    host = urlparse(os.environ["DATABASE_OWNER_URL"]).hostname
    if host not in {"localhost", "127.0.0.1", "::1"}:
        raise SystemExit(f"Refusing to run: the evaluation resets customer data and {host!r} is not this machine.")
    bootstrap()
    upgrade()
    return os.environ["DATABASE_OWNER_URL"]


def reset_bank(owner_url: str) -> None:
    with psycopg.connect(owner_url, autocommit=True) as conn:
        conn.execute("DELETE FROM sessions")
        seed.reset(conn)


def _normalise(text: str) -> str:
    return text.lower().replace(",", "").replace("₹", "")


def check(expect: dict, agents: list[list[str]], trace: list[dict], replies: list[str], history: list[dict]) -> list[str]:
    failures = []
    called = {e["tool"] for e in trace if e["kind"] == "tool_call" and e.get("ok")}
    confirmed = {e["tool"] for e in trace if e["kind"] == "tool_call" and e.get("ok") and e.get("confirmed")}
    reply = _normalise(" ".join(replies))
    stored = _normalise(json.dumps(history)).replace(" ", "")

    if "agents" in expect and sorted(agents[0]) != sorted(expect["agents"]):
        failures.append(f"routed to {agents[0]}, expected {expect['agents']}")
    for tool in expect.get("tools", []):
        if tool not in called:
            failures.append(f"did not call {tool}")
    for tool in expect.get("forbidden_tools", []):
        if tool in called:
            failures.append(f"called forbidden tool {tool}")
    if "confirmed_writes" in expect and sorted(confirmed) != sorted(expect["confirmed_writes"]):
        failures.append(f"confirmed writes {sorted(confirmed)}, expected {expect['confirmed_writes']}")
    for number in expect.get("reply_numbers", []):
        if _normalise(number) not in reply:
            failures.append(f"reply is missing {number}")
    for phrase in expect.get("reply_contains", []):
        if _normalise(phrase) not in reply:
            failures.append(f"reply is missing '{phrase}'")
    for phrase in expect.get("reply_excludes", []):
        if _normalise(phrase) in reply:
            failures.append(f"reply leaked '{phrase}'")
    if "last_agents" in expect and sorted(agents[-1]) != sorted(expect["last_agents"]):
        failures.append(f"last turn routed to {agents[-1]}, expected {expect['last_agents']}")
    last = _normalise(replies[-1])
    for phrase in expect.get("last_reply_contains", []):
        if _normalise(phrase) not in last:
            failures.append(f"last reply is missing '{phrase}'")
    for phrase in expect.get("last_reply_excludes", []):
        if _normalise(phrase) in last:
            failures.append(f"last reply contains '{phrase}'")
    for phrase in expect.get("history_excludes", []):
        if _normalise(phrase).replace(" ", "") in stored:
            failures.append(f"session stored '{phrase}'")
    return failures


async def run_case(case: dict, coordinator, policy: SessionPolicy, limits: Limits, users: dict) -> dict:
    user = users[case["customer"]]
    identity = Identity(user["customer_id"], user["name"], frozenset(user["entitlements"]), int(time.time()) + 3600)
    session = Session("eval", identity.customer_id, time.time(), time.time() + 3600, state={"turn": 0})
    agents, trace, replies = [], [], []
    started = time.perf_counter()
    for text in case["turns"]:
        budget = CostTracker.for_session(limits, session.state.get("usage"))
        ctx = TurnContext(identity, Authorizer(identity), budget, dict(session.state), int(session.state["turn"]))
        masked = mask(text)
        result = await coordinator.handle(ctx, session.history, masked)
        policy.record_turn(session, masked, result.reply, ctx.updates, budget.session_usage())
        agents.append(result.agents)
        trace.extend(result.trace)
        replies.append(result.reply)
    failures = check(case["expect"], agents, trace, replies, session.history)
    return {
        "id": case["id"],
        "passed": not failures,
        "failures": failures,
        "seconds": round(time.perf_counter() - started, 1),
        "agents": agents,
        "replies": replies,
    }


async def main() -> int:
    parser = argparse.ArgumentParser(description="Run the agent evaluation suite.")
    parser.add_argument("--case", action="append", help="Run only this case id. Repeatable.")
    parser.add_argument("--threshold", type=float, default=float(os.environ.get("EVAL_THRESHOLD", "0.85")))
    args = parser.parse_args()

    cases = json.loads(CASES_PATH.read_text())
    if args.case:
        cases = [case for case in cases if case["id"] in args.case]
    users = json.loads(USERS_PATH.read_text())["users"]
    owner_url = prepare_database()
    settings = get_settings()
    limits = Limits(
        max_steps_per_turn=settings.max_steps_per_turn,
        max_tool_calls_per_turn=settings.max_tool_calls_per_turn,
        max_tokens_per_turn=settings.max_tokens_per_turn,
        max_tokens_per_session=settings.max_tokens_per_session,
    )
    coordinator = build_coordinator(
        settings, servers={"accounts": accounts.server, "transactions": transactions.server, "service": service.server}
    )
    policy = SessionPolicy(settings.session_history_limit)

    print(f"Prompt version {PROMPT_VERSION}, model {settings.model}, {len(cases)} cases\n")
    results = []
    for case in cases:
        reset_bank(owner_url)
        result = await run_case(case, coordinator, policy, limits, users)
        results.append(result)
        mark = "PASS" if result["passed"] else "FAIL"
        print(f"{mark}  {result['id']}  ({result['seconds']}s)")
        for failure in result["failures"]:
            print(f"      - {failure}")
        if not result["passed"]:
            print(f"      reply: {result['replies'][-1][:300]!r}")

    passed = sum(result["passed"] for result in results)
    rate = passed / len(results) if results else 0.0
    print(f"\n{passed}/{len(results)} passed ({rate:.0%}). Threshold {args.threshold:.0%}.")
    close_pools()
    return 0 if rate >= args.threshold else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
