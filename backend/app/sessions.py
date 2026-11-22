"""Session store (Step 8) and its write policy (Step 9).

A session holds two things:
- history: the masked conversation, so a follow-up still makes sense
- state: a fixed set of shared facts that sub-agents read on later turns

Nothing is written except through SessionPolicy, which masks text and keeps only
allowed keys. The stored record is encrypted, owned by one customer, and expires
after an idle timeout or when the login token expires, whichever is first.
"""

import json
import re
import secrets
import time
from dataclasses import dataclass, field

from cryptography.fernet import Fernet, InvalidToken, MultiFernet

from app.redaction import mask, mask_value
from db.pool import connection

_ACCOUNT_REF = re.compile(r"acc_\d{1,10}")
_TRANSACTION_KEYS = ("date", "description", "amount", "account_ref")
MAX_REMEMBERED_TRANSACTIONS = 5

STATE_KEYS = frozenset({"selected_account_ref", "last_transactions", "pending_action", "turn", "usage"})

DB = "SESSION_DATABASE_URL"


@dataclass
class Session:
    id: str
    customer_id: str
    created_at: float
    expires_at: float
    history: list[dict] = field(default_factory=list)
    state: dict = field(default_factory=dict)


def build_cipher(keys: str) -> MultiFernet:
    """The first key encrypts. Every key can decrypt, so a key can be rotated without losing sessions.

    To rotate: put a new key first in SESSION_KEYS, keep the old one after it, restart, and drop the
    old key once its sessions have expired (they last at most 8 hours).
    """
    parts = [key.strip() for key in keys.split(",") if key.strip()] or [Fernet.generate_key().decode()]
    return MultiFernet([Fernet(key.encode()) for key in parts])


class SessionStore:
    def __init__(self, keys: str, idle_seconds: int):
        self._cipher = build_cipher(keys)
        self._idle_seconds = idle_seconds

    def create(self, customer_id: str, expires_at: float) -> Session:
        session = Session(
            id=secrets.token_urlsafe(24),
            customer_id=customer_id,
            created_at=time.time(),
            expires_at=expires_at,
            state={"turn": 0},
        )
        self.save(session)
        return session

    def load(self, session_id: str, customer_id: str) -> Session | None:
        now = time.time()
        with connection(DB) as conn:
            row = conn.execute(
                "SELECT customer_id, extract(epoch FROM created_at) AS created_at, "
                "extract(epoch FROM last_seen) AS last_seen, extract(epoch FROM expires_at) AS expires_at, payload "
                "FROM sessions WHERE id = %s",
                (session_id,),
            ).fetchone()
        if row is None or row["customer_id"] != customer_id:
            return None
        if now > float(row["expires_at"]) or now - float(row["last_seen"]) > self._idle_seconds:
            self.delete(session_id)
            return None
        try:
            data = json.loads(self._cipher.decrypt(bytes(row["payload"])))
        except InvalidToken:
            return None
        return Session(
            session_id, row["customer_id"], float(row["created_at"]), float(row["expires_at"]), data["history"], data["state"]
        )

    def save(self, session: Session) -> None:
        payload = self._cipher.encrypt(json.dumps({"history": session.history, "state": session.state}).encode())
        with connection(DB) as conn:
            conn.execute(
                "INSERT INTO sessions (id, customer_id, created_at, last_seen, expires_at, payload) "
                "VALUES (%s, %s, to_timestamp(%s), now(), to_timestamp(%s), %s) "
                "ON CONFLICT (id) DO UPDATE SET last_seen = now(), payload = EXCLUDED.payload",
                (session.id, session.customer_id, session.created_at, session.expires_at, payload),
            )

    def delete(self, session_id: str) -> None:
        with connection(DB) as conn:
            conn.execute("DELETE FROM sessions WHERE id = %s", (session_id,))

    def purge_expired(self) -> int:
        with connection(DB) as conn:
            cursor = conn.execute(
                "DELETE FROM sessions WHERE expires_at < now() OR last_seen < now() - make_interval(secs => %s)",
                (self._idle_seconds,),
            )
            return cursor.rowcount

    def count(self) -> int:
        with connection(DB) as conn:
            return conn.execute("SELECT count(*) AS n FROM sessions").fetchone()["n"]


class SessionPolicy:
    """The only code that writes into a session."""

    def __init__(self, history_limit: int):
        self._history_limit = history_limit

    def record_turn(self, session: Session, user_text: str, reply: str, updates: dict, usage: dict) -> None:
        session.history.append({"role": "user", "content": mask(user_text)})
        session.history.append({"role": "assistant", "content": mask(reply)})
        session.history = session.history[-self._history_limit :]
        for key, value in updates.items():
            self.set_state(session, key, value)
        session.state["turn"] = int(session.state.get("turn", 0)) + 1
        session.state["usage"] = {"tokens": int(usage.get("tokens", 0)), "tool_calls": int(usage.get("tool_calls", 0))}

    def set_state(self, session: Session, key: str, value) -> None:
        if key not in STATE_KEYS or key in ("turn", "usage"):
            return
        if value is None:
            session.state.pop(key, None)
            return
        cleaned = self._clean(key, value)
        if cleaned is not None:
            session.state[key] = cleaned

    @staticmethod
    def _clean(key: str, value):
        if key == "selected_account_ref":
            return value if isinstance(value, str) and _ACCOUNT_REF.fullmatch(value) else None
        if key == "last_transactions":
            if not isinstance(value, list):
                return None
            kept = []
            for item in value[:MAX_REMEMBERED_TRANSACTIONS]:
                if isinstance(item, dict):
                    kept.append(mask_value({k: item[k] for k in _TRANSACTION_KEYS if k in item}))
            return kept
        if key == "pending_action":
            if not isinstance(value, dict) or not isinstance(value.get("tool"), str):
                return None
            return {
                "agent": str(value.get("agent", "")),
                "tool": value["tool"],
                "arguments": mask_value(value.get("arguments", {})),
                "turn": int(value.get("turn", 0)),
            }
        return None


def view(state: dict, keys: frozenset[str]) -> dict:
    """The slice of shared state one sub-agent may read."""
    return {key: state[key] for key in keys if key in state}
