"""A deterministic stand-in for Ollama, used by CI, the end-to-end tests, and the load test.

It speaks the same /api/chat protocol, so the whole real system runs around it: routing, tool
calls over MCP, the preview-then-confirm rule, redaction, sessions, audit rows. Only the "thinking"
is replaced by keyword rules, which makes every run repeatable and fast.

It is not a model and is never started in the default stack. Compose starts it only with
`-f docker-compose.test.yml`.
"""

import asyncio
import json
import os
import re

from fastapi import FastAPI, Request

app = FastAPI(title="Fake LLM")

DELAY_SECONDS = float(os.environ.get("FAKE_LLM_DELAY_MS", "0")) / 1000

ROUTES = (
    ("transactions", ("transaction", "debit", "credit", "spent", "statement", "swiggy", "unknown merchant", "payment")),
    ("accounts", ("balance",)),
    ("service", ("address", "cheque", "kyc", "limit", "yes", "confirm")),
)


def _last(messages: list[dict], role: str) -> str:
    for message in reversed(messages):
        if message.get("role") == role:
            return str(message.get("content") or "")
    return ""


def _route(text: str) -> list[str]:
    lowered = text.lower()
    return [name for name, words in ROUTES if any(word in lowered for word in words)]


def _facts(system: str) -> dict:
    match = re.search(r"Known facts from earlier in this conversation: (\{.*\})", system)
    return json.loads(match.group(1)) if match else {}


def _call(name: str, **arguments) -> dict:
    return {"role": "assistant", "content": "", "tool_calls": [{"function": {"name": name, "arguments": arguments}}]}


def _say(text: str) -> dict:
    return {"role": "assistant", "content": text}


def _describe(tool: str, data: dict) -> str:
    if "error" in data:
        return str(data["error"])
    if tool == "balance_enquiry":
        parts = [f"{a['account_ref']} ({a['type']}) INR {a['balance']:.2f}" for a in data["accounts"]]
        return "Your balance: " + "; ".join(parts) + "."
    if tool == "transaction_details":
        rows = [f"{t['date']} {t['description']} {t['amount']:.2f}" for t in data["transactions"]]
        return "Recent transactions: " + "; ".join(rows) + "." if rows else "I found no matching transactions."
    if data.get("status") == "needs_confirmation":
        return f"{data['summary']}. Reply yes to confirm."
    if data.get("status") == "done":
        return f"Done. Your reference is {data.get('request_id', 'unknown')}."
    if tool == "statement_request":
        return f"Your statement will be sent to {data.get('deliver_to', 'your email')}. Reference {data.get('request_id')}."
    return "Done."


def _tool_reply(system: str, messages: list[dict], tools: list[dict]) -> dict:
    names = {t["function"]["name"] for t in tools}
    last_message = messages[-1] if messages else {}
    if last_message.get("role") == "tool":
        return _say(_describe(str(last_message.get("tool_name")), json.loads(last_message.get("content") or "{}")))

    text = _last(messages, "user").lower()
    if "balance" in text and "balance_enquiry" in names:
        kind = "current" if "current" in text else "savings" if "savings" in text else None
        return _call("balance_enquiry", **({"account_type": kind} if kind else {}))
    if "transaction_details" in names and any(
        w in text for w in ("transaction", "debit", "credit", "spent", "swiggy", "unknown")
    ):
        arguments: dict = {"limit": 5}
        amount = re.search(r"(\d+(?:\.\d+)?)\s*(?:rs|inr|rupees)?\b", text)
        if "unknown" in text:
            arguments["description"] = "unknown"
        elif "swiggy" in text:
            arguments["description"] = "swiggy"
        elif amount and ("of" in text or "rs" in text):
            arguments["amount"] = float(amount.group(1))
        return _call("transaction_details", **arguments)
    if "statement" in text and "statement_request" in names:
        return _call("statement_request", months=3)
    pending = _facts(system).get("pending_action") or {}
    if text.strip(" .!") in ("yes", "confirm", "yes please") and pending.get("tool") in names:
        return _call(pending["tool"], **{**pending.get("arguments", {}), "confirm": True})
    if "cheque" in text and "cheque_book_request" in names:
        return _call("cheque_book_request", leaves=25)
    if "address" in text and "change_of_address" in names:
        match = re.search(r"to (.+\d{6})", _last(messages, "user"), re.IGNORECASE)
        if match:
            return _call("change_of_address", new_address=match.group(1))
        return _say("What is the new address, including the 6-digit PIN code?")
    if "kyc" in text and "kyc_update" in names:
        return _call("kyc_update", document_type="pan", document_last4="1234")
    if "limit" in text:
        if "increase_credit_card_limit" not in names:
            return _say("I cannot do that for you.")
        amount = re.search(r"(\d{5,7})", text)
        if amount:
            return _call("increase_credit_card_limit", new_limit=float(amount.group(1)))
    return _say("SKIP")


@app.post("/api/chat")
async def chat(request: Request) -> dict:
    if DELAY_SECONDS:
        await asyncio.sleep(DELAY_SECONDS)
    body = await request.json()
    messages = body.get("messages", [])
    tools = body.get("tools") or []
    system = str(messages[0].get("content") or "") if messages else ""
    if body.get("format") == "json":
        reply = _say(json.dumps({"agents": _route(_last(messages, "user"))}))
    elif tools:
        reply = _tool_reply(system, messages, tools)
    else:
        reply = _say("I can help with balances, transactions, statements, address changes, cheque books, KYC and card limits.")
    return {"model": body.get("model"), "message": reply, "prompt_eval_count": 40, "eval_count": 12, "done": True}


@app.get("/health")
def health() -> dict:
    return {"status": "ok"}
