"""The bank's tables.

Revision ID: 0001
Revises:
"""

from alembic import op

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE customers (
            id          text PRIMARY KEY CHECK (id ~ '^cust_[0-9]{1,10}$'),
            name        text NOT NULL,
            address     text NOT NULL,
            email       text NOT NULL,
            kyc_status  text NOT NULL CHECK (kyc_status IN ('pending', 'verified', 'under_review')),
            created_at  timestamptz NOT NULL DEFAULT now()
        )
        """
    )
    op.execute(
        """
        CREATE TABLE accounts (
            account_ref text PRIMARY KEY CHECK (account_ref ~ '^acc_[0-9]{1,10}$'),
            customer_id text NOT NULL REFERENCES customers (id),
            type        text NOT NULL CHECK (type IN ('savings', 'current')),
            currency    char(3) NOT NULL DEFAULT 'INR',
            balance     numeric(14, 2) NOT NULL
        )
        """
    )
    op.execute("CREATE INDEX accounts_customer_idx ON accounts (customer_id)")
    op.execute(
        """
        CREATE TABLE transactions (
            id          bigserial PRIMARY KEY,
            account_ref text NOT NULL REFERENCES accounts (account_ref),
            txn_date    date NOT NULL,
            description text NOT NULL,
            amount      numeric(14, 2) NOT NULL
        )
        """
    )
    op.execute("CREATE INDEX transactions_account_date_idx ON transactions (account_ref, txn_date DESC, id DESC)")
    op.execute(
        """
        CREATE TABLE cards (
            card_ref     text PRIMARY KEY CHECK (card_ref ~ '^card_[0-9]{1,10}$'),
            customer_id  text NOT NULL REFERENCES customers (id),
            type         text NOT NULL CHECK (type IN ('credit', 'debit')),
            last4        char(4) NOT NULL,
            credit_limit numeric(14, 2) NOT NULL CHECK (credit_limit >= 0),
            outstanding  numeric(14, 2) NOT NULL DEFAULT 0
        )
        """
    )
    op.execute("CREATE INDEX cards_customer_idx ON cards (customer_id)")
    op.execute(
        """
        CREATE TABLE service_requests (
            request_id   text PRIMARY KEY,
            customer_id  text NOT NULL REFERENCES customers (id),
            kind         text NOT NULL,
            requested_on timestamptz NOT NULL DEFAULT now(),
            status       text NOT NULL DEFAULT 'submitted',
            details      jsonb NOT NULL DEFAULT '{}'::jsonb
        )
        """
    )
    op.execute("CREATE INDEX service_requests_customer_idx ON service_requests (customer_id, requested_on DESC)")


def downgrade() -> None:
    for table in ("service_requests", "cards", "transactions", "accounts", "customers"):
        op.execute(f"DROP TABLE IF EXISTS {table}")  # noqa: S608 - fixed table names
