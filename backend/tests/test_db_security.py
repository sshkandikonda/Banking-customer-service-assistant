"""What each database role can and cannot do. These are the grants that make the MCP servers least-privilege."""

import os

import psycopg
import pytest

pytestmark = pytest.mark.usefixtures("fresh_bank")


def connect(role: str, password_env: str) -> psycopg.Connection:
    port = os.environ.get("TEST_PG_PORT", "55432")
    return psycopg.connect(f"postgresql://{role}:{os.environ[password_env]}@localhost:{port}/assistant", autocommit=True)


@pytest.fixture
def accounts():
    with connect("mcp_accounts", "ACCOUNTS_DB_PASSWORD") as conn:
        yield conn


@pytest.fixture
def transactions():
    with connect("mcp_transactions", "TRANSACTIONS_DB_PASSWORD") as conn:
        yield conn


@pytest.fixture
def service():
    with connect("mcp_service", "SERVICE_DB_PASSWORD") as conn:
        yield conn


@pytest.fixture
def api():
    with connect("api_app", "API_DB_PASSWORD") as conn:
        yield conn


def denied(conn, query):
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        conn.execute(query)


def test_accounts_server_reads_balances_only(accounts):
    assert accounts.execute("SELECT count(*) FROM accounts").fetchone()[0] == 4
    denied(accounts, "SELECT * FROM transactions")
    denied(accounts, "SELECT * FROM cards")
    denied(accounts, "UPDATE accounts SET balance = 0")
    denied(accounts, "INSERT INTO service_requests (request_id, customer_id, kind) VALUES ('x', 'cust_101', 'x')")


def test_transactions_server_cannot_change_customer_data(transactions):
    assert transactions.execute("SELECT count(*) FROM transactions").fetchone()[0] > 0
    denied(transactions, "UPDATE customers SET address = 'x'")
    denied(transactions, "UPDATE accounts SET balance = 0")
    denied(transactions, "DELETE FROM transactions")
    denied(transactions, "SELECT * FROM cards")


def test_service_server_can_only_change_specific_columns(service):
    service.execute("UPDATE customers SET address = '1 Test Road, Pune 411001' WHERE id = 'cust_101'")
    service.execute("UPDATE cards SET credit_limit = credit_limit")
    denied(service, "UPDATE customers SET email = 'x@example.com'")
    denied(service, "UPDATE accounts SET balance = 0")
    denied(service, "UPDATE cards SET outstanding = 0")
    denied(service, "SELECT * FROM transactions")


def test_api_cannot_see_any_bank_table(api):
    for table in ("customers", "accounts", "transactions", "cards", "service_requests"):
        denied(api, f"SELECT * FROM {table}")
    api.execute("SELECT count(*) FROM sessions")


def test_nobody_but_the_owner_reads_the_audit_log(accounts, transactions, service, api):
    for conn in (accounts, transactions, service, api):
        denied(conn, "SELECT * FROM audit_log")
        denied(conn, "DELETE FROM audit_log")


def test_read_only_server_cannot_even_append_to_the_audit_log(accounts):
    denied(accounts, "SELECT audit_append('x', NULL, NULL, NULL, NULL)")


def test_customer_id_format_is_enforced_by_the_database(owner):
    with pytest.raises(psycopg.errors.CheckViolation):
        owner.execute("INSERT INTO customers (id, name, address, email, kyc_status) VALUES ('x', 'n', 'a', 'e', 'verified')")
