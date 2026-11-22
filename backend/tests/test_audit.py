import os

import psycopg
import pytest

from app import audit

pytestmark = pytest.mark.usefixtures("fresh_bank")


def superuser():
    port = os.environ.get("TEST_PG_PORT", "55432")
    return psycopg.connect(f"postgresql://postgres:devadminpassword123@localhost:{port}/assistant", autocommit=True)


def verify(owner):
    return owner.execute("SELECT * FROM audit_verify()").fetchone()


def test_rows_are_chained_and_verify(owner):
    audit.append("a", "cust_101", "session-1234567890123456")
    audit.append("b", "cust_101", "session-1234567890123456", {"k": 1})
    audit.append("c", None)
    rows = owner.execute("SELECT id, prev_hash, hash FROM audit_log ORDER BY id").fetchall()
    for earlier, later in zip(rows, rows[1:], strict=False):
        assert later["prev_hash"] == earlier["hash"]
    assert verify(owner)["first_bad_id"] is None


def test_the_session_token_is_never_stored(owner):
    audit.append("x", "cust_101", "session-token-must-not-appear")
    stored = owner.execute("SELECT session_id FROM audit_log ORDER BY id DESC LIMIT 1").fetchone()["session_id"]
    assert stored == audit.session_ref("session-token-must-not-appear")
    assert "token" not in stored


def test_the_owner_cannot_update_delete_or_truncate(owner):
    audit.append("x", "cust_101")
    for statement in ("UPDATE audit_log SET action = 'y'", "DELETE FROM audit_log", "TRUNCATE audit_log"):
        with pytest.raises(psycopg.errors.RaiseException, match="append-only"):
            owner.execute(statement)


def test_tampering_by_a_superuser_is_detected(owner):
    audit.append("first", "cust_101")
    audit.append("second", "cust_101")
    target = owner.execute("SELECT id FROM audit_log ORDER BY id DESC LIMIT 1 OFFSET 1").fetchone()["id"]
    with superuser() as admin:
        admin.execute("SET session_replication_role = replica")  # skips the triggers, as only a superuser can
        admin.execute("UPDATE audit_log SET customer_id = 'cust_999' WHERE id = %s", (target,))
    result = verify(owner)
    assert result["first_bad_id"] == target
    with superuser() as admin:  # leave the log valid for the other tests
        admin.execute("SET session_replication_role = replica")
        admin.execute("UPDATE audit_log SET customer_id = 'cust_101' WHERE id = %s", (target,))
    assert verify(owner)["first_bad_id"] is None


def test_an_audit_outage_does_not_break_read_only_chat(monkeypatch):
    def down(*_a, **_k):
        raise psycopg.OperationalError("down")

    monkeypatch.setattr(audit, "connection", down)
    audit.append("x", "cust_101")  # logs and counts the failure, does not raise
