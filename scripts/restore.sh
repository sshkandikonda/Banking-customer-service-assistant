#!/usr/bin/env bash
# Restore the assistant database from a dump made by scripts/backup.sh.
#
#   make restore f=backups/assistant-<stamp>.dump
#
# This REPLACES the current contents of the assistant database. It stops the API and the tool servers
# first so nothing writes during the restore, then starts them again and checks the audit chain.
set -euo pipefail
cd "$(dirname "$0")/.."

FILE="${1:-}"
[[ -f "$FILE" ]] || { echo "usage: scripts/restore.sh backups/assistant-<stamp>.dump" >&2; exit 2; }
# Compose reads COMPOSE_FILE itself, so the test stack works with:
#   COMPOSE_FILE=docker-compose.yml:docker-compose.test.yml KEYCLOAK_REALM_DIR=./keycloak/generated
COMPOSE=(docker compose)

echo "Stopping services that use the database"
"${COMPOSE[@]}" stop api accounts-mcp transactions-mcp service-mcp >/dev/null

echo "Restoring $FILE"
"${COMPOSE[@]}" exec -T postgres psql -U postgres -d postgres -v ON_ERROR_STOP=1 -q \
  -c "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = 'assistant' AND pid <> pg_backend_pid()" >/dev/null
# Recreate the schema from the dump. Roles and grants are re-applied by the migration job afterwards.
"${COMPOSE[@]}" exec -T postgres psql -U postgres -d assistant -v ON_ERROR_STOP=1 -q \
  -c "DROP SCHEMA public CASCADE; CREATE SCHEMA public;"
"${COMPOSE[@]}" exec -T postgres pg_restore -U postgres -d assistant --no-owner --exit-on-error <"$FILE"

echo "Re-applying roles, ownership and grants"
"${COMPOSE[@]}" run --rm --no-deps migrate python -c "
import os, psycopg
from db.bootstrap import bootstrap
bootstrap()
with psycopg.connect(os.environ['DATABASE_ADMIN_URL'].rsplit('/', 1)[0] + '/assistant', autocommit=True) as c:
    c.execute('ALTER SCHEMA public OWNER TO assistant_owner')
    for kind, rows in (('TABLE', c.execute('SELECT tablename FROM pg_tables WHERE schemaname = %s', ('public',)).fetchall()),
                       ('SEQUENCE', c.execute('SELECT sequencename FROM pg_sequences WHERE schemaname = %s', ('public',)).fetchall())):
        for (name,) in rows:
            c.execute(f'ALTER {kind} public.{name} OWNER TO assistant_owner')
    for (fn,) in c.execute(\"SELECT oid::regprocedure::text FROM pg_proc WHERE pronamespace = 'public'::regnamespace\").fetchall():
        c.execute(f'ALTER FUNCTION {fn} OWNER TO assistant_owner')
" >/dev/null
# The migration is already at head inside the dump, so this only re-applies grants through a fresh run of 0004.
"${COMPOSE[@]}" run --rm --no-deps migrate python -c "
from db.migrate import downgrade, upgrade
downgrade('0003'); upgrade()
" >/dev/null

echo "Starting services"
"${COMPOSE[@]}" start api accounts-mcp transactions-mcp service-mcp >/dev/null

echo -n "Audit chain: "
"${COMPOSE[@]}" exec -T postgres psql -U postgres -d assistant -tAc \
  "SELECT checked || ' rows, ' || coalesce('BROKEN at id ' || first_bad_id, 'intact') FROM audit_verify()"
