"""Grant each service only what it needs.

Revision ID: 0004
Revises: 0003
"""

from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None

ROLES = ("mcp_accounts", "mcp_transactions", "mcp_service", "api_app")


def upgrade() -> None:
    op.execute("REVOKE ALL ON ALL TABLES IN SCHEMA public FROM PUBLIC")
    op.execute("REVOKE ALL ON ALL FUNCTIONS IN SCHEMA public FROM PUBLIC")
    for role in ROLES:
        op.execute(f"GRANT USAGE ON SCHEMA public TO {role}")

    # Accounts MCP server: balances only.
    op.execute("GRANT SELECT ON customers, accounts TO mcp_accounts")

    # Transactions MCP server: reads history, files statement requests.
    op.execute("GRANT SELECT ON customers, accounts, transactions TO mcp_transactions")
    op.execute("GRANT INSERT ON service_requests TO mcp_transactions")

    # Service MCP server: the only role that changes customer data, and only these columns.
    op.execute("GRANT SELECT ON customers, accounts, cards TO mcp_service")
    op.execute("GRANT UPDATE (address, kyc_status) ON customers TO mcp_service")
    op.execute("GRANT UPDATE (credit_limit) ON cards TO mcp_service")
    op.execute("GRANT INSERT ON service_requests TO mcp_service")

    # API: its own sessions. No bank table at all.
    op.execute("GRANT SELECT, INSERT, UPDATE, DELETE ON sessions TO api_app")

    # Nobody reads or writes audit_log directly. They append through the function.
    for role in ("mcp_transactions", "mcp_service", "api_app"):
        op.execute(f"GRANT EXECUTE ON FUNCTION audit_append(text, text, text, text, jsonb) TO {role}")


def downgrade() -> None:
    for role in ROLES:
        op.execute(f"REVOKE ALL ON ALL TABLES IN SCHEMA public FROM {role}")
        op.execute(f"REVOKE ALL ON ALL FUNCTIONS IN SCHEMA public FROM {role}")
        op.execute(f"REVOKE USAGE ON SCHEMA public FROM {role}")
