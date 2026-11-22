"""Shared fixtures.

Database tests run against a real PostgreSQL (`make test-db` starts one on port 55432). They skip with a
clear reason if none is reachable, unless REQUIRE_DB=1, which CI sets so a missing database can never
hide a failure.

Sign-in tests use a throwaway RSA key in place of Keycloak's: `token()` signs with it and the API's key
lookup is patched to hand back the matching public key.
"""

import os
import time
import uuid
from types import SimpleNamespace

import jwt
import psycopg
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa

PORT = os.environ.get("TEST_PG_PORT", "55432")
PASSWORDS = {
    "OWNER_DB_PASSWORD": "owner-password-0123456789",
    "ACCOUNTS_DB_PASSWORD": "accounts-password-0123456789",
    "TRANSACTIONS_DB_PASSWORD": "transactions-password-0123456789",
    "SERVICE_DB_PASSWORD": "service-password-0123456789",
    "API_DB_PASSWORD": "api-password-0123456789",
    "KEYCLOAK_DB_PASSWORD": "keycloak-password-0123456789",
    "METRICS_DB_PASSWORD": "metrics-password-0123456789",
}
for name, value in PASSWORDS.items():
    os.environ.setdefault(name, value)
os.environ.setdefault("DATABASE_ADMIN_URL", f"postgresql://postgres:devadminpassword123@localhost:{PORT}/postgres")
os.environ.setdefault(
    "DATABASE_OWNER_URL", f"postgresql://assistant_owner:{PASSWORDS['OWNER_DB_PASSWORD']}@localhost:{PORT}/assistant"
)
# In-process agent tests run all three MCP servers in one process, so they share the owner role.
# The separate roles and their grants are tested in test_db_security.py.
os.environ["BANK_DATABASE_URL"] = os.environ["DATABASE_OWNER_URL"]
os.environ.setdefault("SESSION_DATABASE_URL", f"postgresql://api_app:{PASSWORDS['API_DB_PASSWORD']}@localhost:{PORT}/assistant")
os.environ.setdefault("OIDC_ISSUER", "https://localhost:8443/auth/realms/bank")
os.environ.setdefault("OIDC_AUDIENCE", "banking-assistant")

from app.agents.context import TurnContext  # noqa: E402
from app.auth import Identity  # noqa: E402
from app.authz import Authorizer  # noqa: E402
from app.cost import CostTracker, Limits  # noqa: E402
from app.llm import ChatResult  # noqa: E402
from db import seed  # noqa: E402
from db.bootstrap import bootstrap  # noqa: E402
from db.migrate import upgrade  # noqa: E402
from db.pool import close_pools  # noqa: E402

LIMITS = Limits(max_steps_per_turn=10, max_tool_calls_per_turn=6, max_tokens_per_turn=24000, max_tokens_per_session=150000)

_PRIVATE_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
_OTHER_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)


@pytest.fixture(scope="session")
def database():
    """Roles, schema, and migrations applied to the test database."""
    try:
        bootstrap()
        upgrade()
    except (psycopg.OperationalError, RuntimeError) as error:
        if os.environ.get("REQUIRE_DB") == "1":
            raise
        pytest.skip(f"No test database ({type(error).__name__}). Run `make test-db`.")
    yield
    close_pools()


@pytest.fixture
def fresh_bank(database):
    """The three lab customers, and no sessions."""
    with psycopg.connect(os.environ["DATABASE_OWNER_URL"], autocommit=True) as conn:
        conn.execute("DELETE FROM sessions")
        seed.reset(conn)
    yield


@pytest.fixture
def owner():
    """A connection as the table owner, for reading back what the code wrote."""
    with psycopg.connect(os.environ["DATABASE_OWNER_URL"], autocommit=True, row_factory=psycopg.rows.dict_row) as conn:
        yield conn


@pytest.fixture(autouse=True)
def fake_identity_provider(monkeypatch):
    """Stand in for Keycloak's public keys."""
    from app import auth

    public_key = _PRIVATE_KEY.public_key()
    monkeypatch.setattr(
        auth, "_jwks_client", lambda: SimpleNamespace(get_signing_key_from_jwt=lambda _token: SimpleNamespace(key=public_key))
    )


class ScriptedModel:
    """Returns scripted messages in order and records what it was sent."""

    def __init__(self, *replies, provider="fake"):
        self.replies = list(replies)
        self.calls = []
        self.provider = provider
        self.model = "fake-model"

    async def chat(self, messages, tools=None, json_mode=False):
        self.calls.append({"messages": messages, "tools": tools, "json_mode": json_mode})
        return ChatResult(self.replies.pop(0), 10, 5)


def text(content: str) -> dict:
    return {"role": "assistant", "content": content}


def tool_call(name: str, **arguments) -> dict:
    return {"role": "assistant", "content": "", "tool_calls": [{"function": {"name": name, "arguments": arguments}}]}


def identity(customer_id="cust_101", name="Priya Shah", entitlements=()) -> Identity:
    return Identity(customer_id, name, frozenset(entitlements), int(time.time()) + 600)


def context(
    who: Identity | None = None,
    state: dict | None = None,
    turn: int = 0,
    limits: Limits = LIMITS,
    session_id: str = "",
) -> TurnContext:
    who = who or identity()
    return TurnContext(who, Authorizer(who), CostTracker(limits), dict(state or {}), turn, session_id=session_id)


def token(customer_id="cust_101", name="Priya Shah", entitlements=(), signing_key=None, algorithm="RS256", **overrides) -> str:
    """An access token shaped like Keycloak's."""
    now = int(time.time())
    claims = {
        "iss": os.environ["OIDC_ISSUER"],
        "aud": os.environ["OIDC_AUDIENCE"],
        "sub": str(uuid.uuid4()),
        "customer_id": customer_id,
        "name": name,
        "realm_access": {"roles": ["offline_access", "default-roles-bank", *entitlements]},
        "iat": now,
        "exp": now + 600,
        **overrides,
    }
    claims = {key: value for key, value in claims.items() if value is not None}
    return jwt.encode(claims, signing_key or _PRIVATE_KEY, algorithm=algorithm)


def token_signed_by_attacker(**kwargs) -> str:
    return token(signing_key=_OTHER_KEY, **kwargs)
