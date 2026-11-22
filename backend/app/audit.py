"""The API's side of the audit log (Step 12).

Rows are appended with the database function audit_append(), the only way any service can write to
the log. It chains each row to the one before it, so edits and deletions are detectable.

The session token is never stored. Rows carry a short hash of it, which is enough to group the rows
of one conversation without giving anyone a usable token.

A failed read-only audit append is logged and counted but does not stop the reply. Writes to bank
data append their audit row in the same transaction, so they never happen without one.
"""

import hashlib
import logging

from app.observability import AUDIT_APPENDS
from app.tracing import current_trace_id
from db.pool import UNAVAILABLE, connection

log = logging.getLogger("assistant")

DB = "SESSION_DATABASE_URL"


def session_ref(session_id: str | None) -> str | None:
    if not session_id:
        return None
    return hashlib.sha256(session_id.encode()).hexdigest()[:16]


def append(action: str, customer_id: str | None, session_id: str | None = None, details: dict | None = None) -> None:
    from psycopg.types.json import Jsonb

    try:
        with connection(DB) as conn:
            conn.execute(
                "SELECT audit_append(%s, %s, %s, %s, %s)",
                (action, customer_id, session_ref(session_id), current_trace_id(), Jsonb(details or {})),
            )
        AUDIT_APPENDS.labels("ok").inc()
    except UNAVAILABLE as error:
        AUDIT_APPENDS.labels("failed").inc()
        log.error("audit append failed for %s: %s", action, error)
