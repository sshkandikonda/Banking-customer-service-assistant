import time

import pytest
from cryptography.fernet import Fernet

from app.sessions import SessionPolicy, SessionStore, build_cipher

pytestmark = pytest.mark.usefixtures("fresh_bank")


def store(idle=900, keys=""):
    return SessionStore(keys, idle)


def test_payload_is_encrypted_at_rest(owner):
    sessions = store()
    session = sessions.create("cust_101", time.time() + 600)
    SessionPolicy(20).record_turn(session, "what is my balance", "84250.75", {}, {})
    sessions.save(session)
    raw = bytes(owner.execute("SELECT payload FROM sessions").fetchone()["payload"])
    assert b"balance" not in raw and b"84250" not in raw


def test_another_customer_cannot_load_the_session():
    sessions = store()
    session = sessions.create("cust_101", time.time() + 600)
    assert sessions.load(session.id, "cust_102") is None
    assert sessions.load(session.id, "cust_101") is not None


def test_idle_session_expires():
    sessions = store(idle=0)
    session = sessions.create("cust_101", time.time() + 600)
    time.sleep(0.05)
    assert sessions.load(session.id, "cust_101") is None


def test_session_past_its_token_expiry_is_gone():
    sessions = store()
    session = sessions.create("cust_101", time.time() - 1)
    assert sessions.load(session.id, "cust_101") is None


def test_purge_removes_expired_sessions():
    sessions = store()
    sessions.create("cust_101", time.time() - 1)
    live = sessions.create("cust_101", time.time() + 600)
    assert sessions.purge_expired() == 1
    assert sessions.load(live.id, "cust_101") is not None


def test_key_rotation_keeps_old_sessions_readable():
    old, new = Fernet.generate_key().decode(), Fernet.generate_key().decode()
    session = store(keys=old).create("cust_101", time.time() + 600)
    assert store(keys=f"{new},{old}").load(session.id, "cust_101") is not None
    assert store(keys=new).load(session.id, "cust_101") is None  # the old key is gone, so the session is unreadable


def test_first_key_encrypts():
    old, new = Fernet.generate_key().decode(), Fernet.generate_key().decode()
    token = build_cipher(f"{new},{old}").encrypt(b"x")
    assert Fernet(new.encode()).decrypt(token) == b"x"


def test_policy_masks_cards_and_drops_unknown_keys():
    session = store().create("cust_101", time.time() + 600)
    SessionPolicy(20).record_turn(
        session,
        "card 4111111111111111",
        "ok",
        {"raw_tool_payload": {"x": 1}, "selected_account_ref": "acc_1", "last_transactions": [{"amount": 1, "secret": 2}]},
        {"tokens": 5},
    )
    assert "4111111111111111" not in session.history[0]["content"]
    assert "raw_tool_payload" not in session.state
    assert session.state["last_transactions"] == [{"amount": 1}]
    assert session.state["turn"] == 1


def test_policy_rejects_a_bad_account_ref():
    session = store().create("cust_101", time.time() + 600)
    SessionPolicy(20).set_state(session, "selected_account_ref", "anything; drop table")
    assert "selected_account_ref" not in session.state
