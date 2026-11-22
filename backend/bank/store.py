"""The bank's internal APIs (Step 2), backed by PostgreSQL.

In a real bank these are existing services. In the lab they are SQL against one
database. The MCP servers (Step 5) are the only callers, and each connects with
its own database role, so a server can only do what its grants allow.

Every function takes the customer id as its first argument. That id always comes
from the verified login, never from the model.

Write functions take `confirm`. With `confirm=False` they return a preview and
change nothing. The agent decides when a confirmed call is allowed. A confirmed
write and its audit row are one transaction: both happen or neither does.
"""

import re
import uuid
from contextvars import ContextVar
from datetime import date
from decimal import Decimal

import psycopg
from psycopg.types.json import Jsonb

from db.pool import connection

CHEQUE_BOOK_LEAVES = (25, 50)
KYC_DOCUMENTS = ("aadhaar", "pan", "passport")
MAX_TRANSACTIONS = 20

# Set by the MCP layer for each tool call, so audit rows can be tied to a chat session and a trace.
audit_context: ContextVar[dict | None] = ContextVar("audit_context", default=None)


class BankError(ValueError):
    """A request the bank refuses, with a message that is safe to show the customer."""


def _money(value: Decimal | float | None) -> float | None:
    return None if value is None else float(value)


def _customer(conn: psycopg.Connection, customer_id: str, lock: bool = False) -> dict:
    row = conn.execute(
        # The only dynamic part is a fixed keyword; the customer id is a bound parameter.
        "SELECT id, name, address, email, kyc_status FROM customers WHERE id = %s" + (" FOR UPDATE" if lock else ""),  # nosec B608
        (customer_id,),
    ).fetchone()
    if row is None:
        raise BankError("Unknown customer.")
    return row


def _accounts(conn: psycopg.Connection, customer_id: str) -> list[dict]:
    return conn.execute(
        "SELECT account_ref, type, currency, balance FROM accounts WHERE customer_id = %s ORDER BY account_ref",
        (customer_id,),
    ).fetchall()


def _options(accounts: list[dict]) -> str:
    return ", ".join(f"{a['account_ref']} ({a['type']})" for a in accounts)


def _pick_account(accounts: list[dict], account_ref: str | None) -> dict:
    if account_ref:
        for account in accounts:
            if account["account_ref"] == account_ref:
                return account
        raise BankError(f"No account {account_ref} for this customer. Their accounts are: {_options(accounts)}.")
    if len(accounts) == 1:
        return accounts[0]
    raise BankError(f"Which account? Options: {_options(accounts)}.")


def _pick_card(conn: psycopg.Connection, customer_id: str, card_ref: str | None, lock: bool = False) -> dict:
    cards = conn.execute(
        # The only dynamic part is a fixed keyword; the customer id is a bound parameter.
        "SELECT card_ref, last4, credit_limit FROM cards WHERE customer_id = %s AND type = 'credit' "  # nosec B608
        "ORDER BY card_ref" + (" FOR UPDATE" if lock else ""),
        (customer_id,),
    ).fetchall()
    if not cards:
        raise BankError("This customer has no credit card.")
    if card_ref:
        for card in cards:
            if card["card_ref"] == card_ref:
                return card
        raise BankError(f"No card {card_ref} for this customer.")
    if len(cards) == 1:
        return cards[0]
    raise BankError("Which card? Options: " + ", ".join(c["card_ref"] for c in cards) + ".")


def _mask_email(email: str) -> str:
    name, _, domain = email.partition("@")
    return f"{name[:1]}***@{domain}"


def _new_request(conn: psycopg.Connection, customer_id: str, kind: str, details: dict) -> dict:
    request = {
        "request_id": f"req_{uuid.uuid4().hex[:8]}",
        "kind": kind,
        "requested_on": date.today().isoformat(),
        "status": "submitted",
        **details,
    }
    conn.execute(
        "INSERT INTO service_requests (request_id, customer_id, kind, details) VALUES (%s, %s, %s, %s)",
        (request["request_id"], customer_id, kind, Jsonb(details)),
    )
    return request


def _audit(conn: psycopg.Connection, action: str, customer_id: str, details: dict) -> None:
    """Append to the hash-chained audit log. Details must never contain personal data."""
    context = audit_context.get() or {}
    conn.execute(
        "SELECT audit_append(%s, %s, %s, %s, %s)",
        (action, customer_id, context.get("session_id"), context.get("trace_id"), Jsonb(details)),
    )


def balance_enquiry(customer_id: str, account_type: str | None = None) -> dict:
    with connection() as conn:
        _customer(conn, customer_id)
        accounts = _accounts(conn, customer_id)
        if account_type:
            wanted = account_type.strip().lower()
            matching = [a for a in accounts if a["type"] == wanted]
            if not matching:
                raise BankError(f"No {account_type} account. Their accounts are: {_options(accounts)}.")
            accounts = matching
    return {
        "accounts": [
            {
                "account_ref": a["account_ref"],
                "type": a["type"],
                "currency": a["currency"],
                "balance": _money(a["balance"]),
            }
            for a in accounts
        ]
    }


def transaction_details(
    customer_id: str,
    account_ref: str | None = None,
    description: str | None = None,
    amount: float | None = None,
    limit: int = 5,
) -> dict:
    if not 1 <= limit <= MAX_TRANSACTIONS:
        raise BankError(f"Ask for between 1 and {MAX_TRANSACTIONS} transactions.")
    with connection() as conn:
        _customer(conn, customer_id)
        accounts = _accounts(conn, customer_id)
        refs = [_pick_account(accounts, account_ref)["account_ref"]] if account_ref else [a["account_ref"] for a in accounts]
        filters, params = ["account_ref = ANY(%s)"], [refs]
        if description:
            filters.append("description ILIKE %s")
            params.append("%" + description.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%")
        if amount is not None:
            filters.append("abs(abs(amount) - %s) < 0.005")
            params.append(abs(amount))
        # `where` is joined from the constant clauses above; every value travels in `params`.
        where = " AND ".join(filters)
        matched = conn.execute(f"SELECT count(*) AS n FROM transactions WHERE {where}", params).fetchone()["n"]  # noqa: S608  # nosec B608
        rows = conn.execute(
            f"SELECT account_ref, txn_date, description, amount FROM transactions WHERE {where} "  # noqa: S608  # nosec B608
            "ORDER BY txn_date DESC, id DESC LIMIT %s",
            [*params, limit],
        ).fetchall()
    return {
        "transactions": [
            {
                "date": r["txn_date"].isoformat(),
                "description": r["description"],
                "amount": _money(r["amount"]),
                "account_ref": r["account_ref"],
            }
            for r in rows
        ],
        "matched": matched,
    }


def statement_request(customer_id: str, account_ref: str | None = None, months: int = 3) -> dict:
    if months not in (1, 3, 6, 12):
        raise BankError("A statement can cover 1, 3, 6, or 12 months.")
    with connection() as conn:
        customer = _customer(conn, customer_id)
        account = _pick_account(_accounts(conn, customer_id), account_ref)
        request = _new_request(conn, customer_id, "statement", {"account_ref": account["account_ref"], "months": months})
        _audit(conn, "statement_request", customer_id, {"request_id": request["request_id"], "months": months})
    return {**request, "deliver_to": _mask_email(customer["email"])}


def change_of_address(customer_id: str, new_address: str, confirm: bool = False) -> dict:
    new_address = " ".join(new_address.split())
    if not 10 <= len(new_address) <= 200 or not re.search(r"\d{6}", new_address):
        raise BankError("Give the full new address, including the 6-digit PIN code.")
    with connection() as conn:
        _customer(conn, customer_id, lock=confirm)
        if not confirm:
            return {
                "status": "needs_confirmation",
                "summary": f"Change the registered address to: {new_address}",
            }
        conn.execute("UPDATE customers SET address = %s WHERE id = %s", (new_address, customer_id))
        request = _new_request(conn, customer_id, "change_of_address", {})
        _audit(conn, "change_of_address", customer_id, {"request_id": request["request_id"]})
    return {**request, "status": "done", "new_address": new_address}


def cheque_book_request(
    customer_id: str,
    account_ref: str | None = None,
    leaves: int = 25,
    confirm: bool = False,
) -> dict:
    if leaves not in CHEQUE_BOOK_LEAVES:
        raise BankError("A cheque book has 25 or 50 leaves.")
    with connection() as conn:
        customer = _customer(conn, customer_id)
        account = _pick_account(_accounts(conn, customer_id), account_ref)
        if not confirm:
            return {
                "status": "needs_confirmation",
                "summary": (
                    f"Send a {leaves}-leaf cheque book for {account['account_ref']} "
                    f"to the registered address: {customer['address']}"
                ),
            }
        request = _new_request(
            conn,
            customer_id,
            "cheque_book",
            {"account_ref": account["account_ref"], "leaves": leaves, "deliver_to": customer["address"]},
        )
        _audit(
            conn,
            "cheque_book_request",
            customer_id,
            {"request_id": request["request_id"], "account_ref": account["account_ref"], "leaves": leaves},
        )
    return {**request, "status": "done"}


def kyc_update(customer_id: str, document_type: str, document_last4: str, confirm: bool = False) -> dict:
    document_type = document_type.lower()
    if document_type not in KYC_DOCUMENTS:
        raise BankError("KYC accepts aadhaar, pan, or passport.")
    if not re.fullmatch(r"[0-9A-Za-z]{4}", document_last4):
        raise BankError("Give only the last 4 characters of the document number.")
    with connection() as conn:
        _customer(conn, customer_id, lock=confirm)
        if not confirm:
            return {
                "status": "needs_confirmation",
                "summary": f"Submit {document_type} ending {document_last4} for KYC review",
            }
        conn.execute("UPDATE customers SET kyc_status = 'under_review' WHERE id = %s", (customer_id,))
        request = _new_request(
            conn, customer_id, "kyc_update", {"document_type": document_type, "document_last4": document_last4}
        )
        _audit(conn, "kyc_update", customer_id, {"request_id": request["request_id"], "document_type": document_type})
    return {**request, "status": "done", "kyc_status": "under_review"}


def increase_credit_card_limit(
    customer_id: str,
    new_limit: float,
    card_ref: str | None = None,
    confirm: bool = False,
) -> dict:
    with connection() as conn:
        _customer(conn, customer_id)
        card = _pick_card(conn, customer_id, card_ref, lock=confirm)
        current = float(card["credit_limit"])
        if not current < new_limit <= current * 2:
            raise BankError(f"The new limit must be above {current:.2f} and at most {current * 2:.2f}.")
        if not confirm:
            return {
                "status": "needs_confirmation",
                "summary": f"Raise the limit on card ending {card['last4']} from {current:.2f} to {new_limit:.2f}",
            }
        conn.execute("UPDATE cards SET credit_limit = %s WHERE card_ref = %s", (new_limit, card["card_ref"]))
        request = _new_request(conn, customer_id, "credit_limit", {"card_ref": card["card_ref"], "new_limit": float(new_limit)})
        _audit(
            conn,
            "increase_credit_card_limit",
            customer_id,
            {"request_id": request["request_id"], "card_ref": card["card_ref"], "from": current, "to": float(new_limit)},
        )
    return {**request, "status": "done", "card_last4": card["last4"], "credit_limit": float(new_limit)}
