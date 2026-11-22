from fastapi.testclient import TestClient

from fakellm.main import app

client = TestClient(app)
TOOLS = [{"function": {"name": n}} for n in ("balance_enquiry", "transaction_details", "statement_request")]


ACCOUNTS = '{"accounts": [{"account_ref": "acc_1", "type": "savings", "balance": 84250.75}]}'


def ask(messages, **extra):
    return client.post("/api/chat", json={"model": "x", "messages": messages, **extra}).json()["message"]


def test_router_picks_agents_from_keywords():
    reply = ask([{"role": "system", "content": "route"}, {"role": "user", "content": "what is my balance"}], format="json")
    assert reply["content"] == '{"agents": ["accounts"]}'


def test_router_can_choose_nothing():
    reply = ask([{"role": "system", "content": "route"}, {"role": "user", "content": "hello"}], format="json")
    assert reply["content"] == '{"agents": []}'


def test_balance_question_becomes_a_tool_call():
    reply = ask([{"role": "system", "content": "s"}, {"role": "user", "content": "current account balance"}], tools=TOOLS)
    call = reply["tool_calls"][0]["function"]
    assert call["name"] == "balance_enquiry" and call["arguments"] == {"account_type": "current"}


def test_tool_result_becomes_a_reply():
    messages = [
        {"role": "system", "content": "s"},
        {"role": "user", "content": "balance"},
        {
            "role": "tool",
            "tool_name": "balance_enquiry",
            "content": '{"accounts": [{"account_ref": "acc_1", "type": "savings", "balance": 84250.75}]}',
        },
    ]
    assert "acc_1 (savings) INR 84250.75" in ask(messages, tools=TOOLS)["content"]


def test_unrelated_message_is_skipped():
    reply = ask([{"role": "system", "content": "s"}, {"role": "user", "content": "weather"}], tools=TOOLS)
    assert reply["content"] == "SKIP"
