"""Append-only, hash-chained audit log.

Every row stores the hash of the row before it, so changing or removing a row
breaks every hash after it. Services cannot read or write the table. They can
only call audit_append(), which takes a lock so the chain is built in order.
Triggers refuse UPDATE, DELETE, and TRUNCATE. audit_verify() walks the chain.

Revision ID: 0003
Revises: 0002
"""

from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None

ROW_TEXT = """concat_ws('|', {prev}, {id}, to_char({ts} AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.US"Z"'),
            {actor}, {action}, coalesce({customer}, ''), coalesce({session}, ''), coalesce({trace}, ''), {details}::text)"""


def _text(prefix: str = "") -> str:
    return ROW_TEXT.format(
        prev=f"{prefix}prev_hash" if prefix else "v_prev",
        id=f"{prefix}id" if prefix else "v_id",
        ts=f"{prefix}ts" if prefix else "v_ts",
        actor=f"{prefix}actor" if prefix else "v_actor",
        action=f"{prefix}action" if prefix else "p_action",
        customer=f"{prefix}customer_id" if prefix else "p_customer_id",
        session=f"{prefix}session_id" if prefix else "p_session_id",
        trace=f"{prefix}trace_id" if prefix else "p_trace_id",
        details=f"{prefix}details" if prefix else "v_details",
    )


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE audit_log (
            id          bigint PRIMARY KEY,
            ts          timestamptz NOT NULL,
            actor       text NOT NULL,
            action      text NOT NULL,
            customer_id text,
            session_id  text,
            trace_id    text,
            details     jsonb NOT NULL DEFAULT '{}'::jsonb,
            prev_hash   text NOT NULL,
            hash        text NOT NULL
        )
        """
    )
    op.execute("CREATE SEQUENCE audit_log_id_seq OWNED BY audit_log.id")
    op.execute("CREATE INDEX audit_log_customer_idx ON audit_log (customer_id, id DESC)")
    op.execute("CREATE INDEX audit_log_trace_idx ON audit_log (trace_id)")

    op.execute(
        """
        CREATE FUNCTION audit_log_immutable() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            RAISE EXCEPTION 'audit_log is append-only';
        END
        $$
        """
    )
    op.execute(
        "CREATE TRIGGER audit_log_no_change BEFORE UPDATE OR DELETE ON audit_log "
        "FOR EACH ROW EXECUTE FUNCTION audit_log_immutable()"
    )
    op.execute(
        "CREATE TRIGGER audit_log_no_truncate BEFORE TRUNCATE ON audit_log "
        "FOR EACH STATEMENT EXECUTE FUNCTION audit_log_immutable()"
    )

    op.execute(
        f"""
        CREATE FUNCTION audit_append(
            p_action text, p_customer_id text, p_session_id text, p_trace_id text, p_details jsonb
        ) RETURNS bigint LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
        DECLARE
            v_prev  text;
            v_id    bigint;
            v_ts    timestamptz := clock_timestamp();
            v_actor text := session_user;
            v_details jsonb := coalesce(p_details, '{{}}'::jsonb);
        BEGIN
            PERFORM pg_advisory_xact_lock(727001);
            SELECT hash INTO v_prev FROM audit_log ORDER BY id DESC LIMIT 1;
            IF v_prev IS NULL THEN
                v_prev := repeat('0', 64);
            END IF;
            v_id := nextval('audit_log_id_seq');
            INSERT INTO audit_log (id, ts, actor, action, customer_id, session_id, trace_id, details, prev_hash, hash)
            VALUES (
                v_id, v_ts, v_actor, p_action, p_customer_id, p_session_id, p_trace_id, v_details,
                v_prev, encode(sha256(convert_to({_text()}, 'UTF8')), 'hex')
            );
            RETURN v_id;
        END
        $$
        """
    )

    op.execute(
        f"""
        CREATE FUNCTION audit_verify() RETURNS TABLE (checked bigint, first_bad_id bigint)
        LANGUAGE plpgsql AS $$
        DECLARE
            r        audit_log%ROWTYPE;
            expected text := repeat('0', 64);
            n        bigint := 0;
        BEGIN
            FOR r IN SELECT * FROM audit_log ORDER BY id LOOP
                n := n + 1;
                IF r.prev_hash <> expected
                   OR r.hash <> encode(sha256(convert_to({_text("r.")}, 'UTF8')), 'hex') THEN
                    RETURN QUERY SELECT n, r.id;
                    RETURN;
                END IF;
                expected := r.hash;
            END LOOP;
            RETURN QUERY SELECT n, NULL::bigint;
        END
        $$
        """
    )


def downgrade() -> None:
    op.execute("DROP FUNCTION IF EXISTS audit_verify()")
    op.execute("DROP FUNCTION IF EXISTS audit_append(text, text, text, text, jsonb)")
    op.execute("DROP TRIGGER IF EXISTS audit_log_no_truncate ON audit_log")
    op.execute("DROP TRIGGER IF EXISTS audit_log_no_change ON audit_log")
    op.execute("DROP FUNCTION IF EXISTS audit_log_immutable()")
    op.execute("DROP TABLE IF EXISTS audit_log")
    op.execute("DROP SEQUENCE IF EXISTS audit_log_id_seq")
