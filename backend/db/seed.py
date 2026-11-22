"""Load the lab customers into an empty database (data/bank.json)."""

import json
from pathlib import Path

import psycopg
from psycopg.types.json import Jsonb

SEED_PATH = Path(__file__).resolve().parents[1] / "data" / "bank.json"

TABLES = ("service_requests", "cards", "transactions", "accounts", "customers")


def is_empty(conn: psycopg.Connection) -> bool:
    return conn.execute("SELECT count(*) FROM customers").fetchone()[0] == 0


def load(conn: psycopg.Connection, path: Path = SEED_PATH) -> int:
    data = json.loads(path.read_text())
    count = 0
    for customer_id, customer in data["customers"].items():
        conn.execute(
            "INSERT INTO customers (id, name, address, email, kyc_status) VALUES (%s, %s, %s, %s, %s)",
            (customer_id, customer["name"], customer["address"], customer["email"], customer["kyc_status"]),
        )
        count += 1
        for account in customer["accounts"]:
            conn.execute(
                "INSERT INTO accounts (account_ref, customer_id, type, currency, balance) VALUES (%s, %s, %s, %s, %s)",
                (account["account_ref"], customer_id, account["type"], account["currency"], account["balance"]),
            )
            # Oldest first, so a higher id is a later transaction.
            for transaction in sorted(account["transactions"], key=lambda t: t["date"]):
                conn.execute(
                    "INSERT INTO transactions (account_ref, txn_date, description, amount) VALUES (%s, %s, %s, %s)",
                    (account["account_ref"], transaction["date"], transaction["description"], transaction["amount"]),
                )
        for card in customer.get("cards", []):
            conn.execute(
                "INSERT INTO cards (card_ref, customer_id, type, last4, credit_limit, outstanding) "
                "VALUES (%s, %s, %s, %s, %s, %s)",
                (card["card_ref"], customer_id, card["type"], card["last4"], card["credit_limit"], card["outstanding"]),
            )
        for request in customer.get("requests", []):
            conn.execute(
                "INSERT INTO service_requests (request_id, customer_id, kind, details) VALUES (%s, %s, %s, %s)",
                (request["request_id"], customer_id, request["kind"], Jsonb(request)),
            )
    return count


def reset(conn: psycopg.Connection) -> None:
    """Empty the bank tables and load the lab customers again. For tests and demos, never for production."""
    conn.execute("TRUNCATE " + ", ".join(TABLES) + " RESTART IDENTITY CASCADE")
    load(conn)
