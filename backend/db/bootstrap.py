"""Create the database roles and the Keycloak database (idempotent).

Runs as the PostgreSQL superuser, once per start of the stack, before the
migrations. It sets up least privilege:

    assistant_owner    owns the tables; runs the migrations; nothing else uses it
    mcp_accounts       reads customers and accounts
    mcp_transactions   reads customers, accounts, transactions; files statement requests
    mcp_service        changes address, KYC status, and card limits; files service requests
    api_app            sessions only, plus the audit function. It cannot read any bank table.
    keycloak           owns its own database
    metrics_ro         monitoring only (pg_monitor): statistics, no table data

Grants on tables are in the migrations. Passwords come from the environment and
are re-applied on every run, so rotating one is: change .env, restart.
"""

import os
import sys

import psycopg
from psycopg import sql

APP_DATABASE = "assistant"
KEYCLOAK_DATABASE = "keycloak"

# role name -> environment variable holding its password
ROLES = {
    "assistant_owner": "OWNER_DB_PASSWORD",
    "mcp_accounts": "ACCOUNTS_DB_PASSWORD",
    "mcp_transactions": "TRANSACTIONS_DB_PASSWORD",
    "mcp_service": "SERVICE_DB_PASSWORD",
    "api_app": "API_DB_PASSWORD",
    "keycloak": "KEYCLOAK_DB_PASSWORD",
    "metrics_ro": "METRICS_DB_PASSWORD",
}
APP_ROLES = [name for name in ROLES if name not in ("assistant_owner", "keycloak", "metrics_ro")]


def _password(role: str) -> str:
    value = os.environ.get(ROLES[role], "")
    if len(value) < 16:
        raise RuntimeError(f"{ROLES[role]} must be set to at least 16 characters.")
    return value


def _role_exists(conn: psycopg.Connection, role: str) -> bool:
    return conn.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", (role,)).fetchone() is not None


def _database_exists(conn: psycopg.Connection, name: str) -> bool:
    return conn.execute("SELECT 1 FROM pg_database WHERE datname = %s", (name,)).fetchone() is not None


def _admin_url(database: str | None = None) -> str:
    url = os.environ.get("DATABASE_ADMIN_URL", "")
    if not url:
        raise RuntimeError("DATABASE_ADMIN_URL is not set.")
    if database is None:
        return url
    return psycopg.conninfo.make_conninfo(url, dbname=database)


def bootstrap() -> None:
    with psycopg.connect(_admin_url("postgres"), autocommit=True) as conn:
        for role in ROLES:
            verb = "ALTER" if _role_exists(conn, role) else "CREATE"
            conn.execute(
                sql.SQL("{} ROLE {} LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE PASSWORD {}").format(
                    sql.SQL(verb), sql.Identifier(role), sql.Literal(_password(role))
                )
            )
        if not _database_exists(conn, APP_DATABASE):
            conn.execute(sql.SQL("CREATE DATABASE {} OWNER assistant_owner").format(sql.Identifier(APP_DATABASE)))
        else:
            conn.execute(sql.SQL("ALTER DATABASE {} OWNER TO assistant_owner").format(sql.Identifier(APP_DATABASE)))
        if not _database_exists(conn, KEYCLOAK_DATABASE):
            conn.execute(sql.SQL("CREATE DATABASE {} OWNER keycloak").format(sql.Identifier(KEYCLOAK_DATABASE)))
        conn.execute(sql.SQL("REVOKE ALL ON DATABASE {} FROM PUBLIC").format(sql.Identifier(APP_DATABASE)))
        conn.execute(sql.SQL("REVOKE ALL ON DATABASE {} FROM PUBLIC").format(sql.Identifier(KEYCLOAK_DATABASE)))
        for role in APP_ROLES:
            conn.execute(sql.SQL("GRANT CONNECT ON DATABASE {} TO {}").format(sql.Identifier(APP_DATABASE), sql.Identifier(role)))

    with psycopg.connect(_admin_url(APP_DATABASE), autocommit=True) as conn:
        conn.execute("ALTER SCHEMA public OWNER TO assistant_owner")
        conn.execute("REVOKE ALL ON SCHEMA public FROM PUBLIC")


if __name__ == "__main__":
    try:
        bootstrap()
    except (psycopg.Error, RuntimeError) as error:
        print(f"bootstrap failed: {error}", file=sys.stderr)
        sys.exit(1)
    print("bootstrap ok")
