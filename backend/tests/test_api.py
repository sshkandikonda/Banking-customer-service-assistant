import psycopg
import pytest
from fastapi.testclient import TestClient

from app.agents.context import TurnResult
from app.llm import ModelUnavailable
from app.main import app
from tests.conftest import token, token_signed_by_attacker


class FakeCoordinator:
    def __init__(self, reply="Your balance is 84,250.75.", error=None):
        self.reply = reply
        self.error = error
        self.seen = []

    async def handle(self, ctx, history, user_text):
        self.seen.append({"customer": ctx.identity.customer_id, "history": list(history), "text": user_text})
        if self.error:
            raise self.error
        ctx.updates["selected_account_ref"] = "acc_1"
        return TurnResult(self.reply, ["accounts"], [])


pytestmark = pytest.mark.usefixtures("fresh_bank")


@pytest.fixture
def client():
    with TestClient(app) as test_client:
        app.state.coordinator = FakeCoordinator()
        yield test_client


def bearer(**kwargs):
    return {"authorization": f"Bearer {token(**kwargs)}"}


def test_no_token_is_401(client):
    assert client.post("/api/chat", json={"message": "hi"}).status_code == 401


def test_forged_token_is_401(client):
    forged = token_signed_by_attacker()
    assert client.post("/api/chat", json={"message": "hi"}, headers={"authorization": f"Bearer {forged}"}).status_code == 401
    garbled = token().rsplit(".", 1)[0] + ".forged"
    assert client.post("/api/chat", json={"message": "hi"}, headers={"authorization": f"Bearer {garbled}"}).status_code == 401


def test_expired_token_is_401(client):
    assert client.post("/api/chat", json={"message": "hi"}, headers=bearer(exp=1)).status_code == 401


def test_customer_id_in_body_is_rejected(client):
    response = client.post("/api/chat", json={"message": "hi", "customer_id": "cust_102"}, headers=bearer())
    assert response.status_code == 422


def test_blank_message_is_400(client):
    assert client.post("/api/chat", json={"message": "   "}, headers=bearer()).status_code == 400


def test_chat_keeps_masked_history_in_the_session(client):
    first = client.post("/api/chat", json={"message": "card 4111 1111 1111 1111 balance?"}, headers=bearer())
    assert first.status_code == 200
    session_id = first.json()["session_id"]
    second = client.post("/api/chat", json={"session_id": session_id, "message": "and again"}, headers=bearer())
    assert second.status_code == 200
    history = app.state.coordinator.seen[1]["history"]
    assert "4111" not in history[0]["content"].replace("ending 1111", "")
    assert app.state.coordinator.seen[0]["text"].startswith("card [card ending 1111]")


def test_another_customer_cannot_use_the_session(client):
    session_id = client.post("/api/chat", json={"message": "hi"}, headers=bearer()).json()["session_id"]
    response = client.post(
        "/api/chat", json={"session_id": session_id, "message": "hi"}, headers=bearer(customer_id="cust_102", name="Rohan Iyer")
    )
    assert response.status_code == 404


def test_model_down_is_503(client):
    app.state.coordinator = FakeCoordinator(error=ModelUnavailable("down"))
    assert client.post("/api/chat", json={"message": "hi"}, headers=bearer()).status_code == 503


def test_metrics_include_host_gauges(client):
    body = client.get("/metrics").text
    assert "host_cpu_percent" in body and "assistant_chat_requests_total" in body


def test_ready_reports_the_database(client):
    assert client.get("/api/ready").json() == {"status": "ok"}


def test_session_start_and_turns_are_audited(client, owner):
    before = owner.execute("SELECT count(*) AS n FROM audit_log").fetchone()["n"]
    session_id = client.post("/api/chat", json={"message": "hi"}, headers=bearer()).json()["session_id"]
    client.post("/api/chat", json={"session_id": session_id, "message": "again"}, headers=bearer())
    client.post("/api/chat/end", json={"session_id": session_id}, headers=bearer())
    rows = owner.execute("SELECT action, customer_id, trace_id FROM audit_log ORDER BY id OFFSET %s", (before,)).fetchall()
    assert [r["action"] for r in rows] == ["session_start", "chat_turn", "chat_turn", "session_end"]
    assert {r["customer_id"] for r in rows} == {"cust_101"}
    assert all(r["trace_id"] for r in rows)


def test_response_carries_the_trace_id(client):
    response = client.post("/api/chat", json={"message": "hi"}, headers=bearer())
    assert len(response.headers["x-trace-id"]) == 32


def test_database_outage_is_a_503_not_a_crash(client, monkeypatch):
    def down(*_a, **_k):
        raise psycopg.OperationalError("down")

    monkeypatch.setattr(app.state.sessions, "create", down)
    assert client.post("/api/chat", json={"message": "hi"}, headers=bearer()).status_code == 503


def test_metrics_include_the_new_signals(client):
    client.post("/api/chat", json={"message": "hi"}, headers=bearer())
    body = client.get("/metrics").text
    assert "assistant_http_request_seconds" in body and "assistant_dependency_up" in body and "assistant_active_sessions" in body
