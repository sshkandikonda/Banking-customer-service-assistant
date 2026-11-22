"""Chat sessions, stored encrypted.

Revision ID: 0002
Revises: 0001
"""

from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE sessions (
            id          text PRIMARY KEY,
            customer_id text NOT NULL,
            created_at  timestamptz NOT NULL,
            last_seen   timestamptz NOT NULL,
            expires_at  timestamptz NOT NULL,
            payload     bytea NOT NULL
        )
        """
    )
    op.execute("CREATE INDEX sessions_expiry_idx ON sessions (expires_at)")
    op.execute("CREATE INDEX sessions_last_seen_idx ON sessions (last_seen)")


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS sessions")
