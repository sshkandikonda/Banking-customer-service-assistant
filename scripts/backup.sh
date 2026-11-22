#!/usr/bin/env bash
# Dump the assistant database (bank data, sessions, audit log) to backups/.
# Keycloak's database is dumped too, so customers' sign-in accounts are covered.
#
#   make backup
#
# Uses pg_dump's custom format: compressed, and restorable table by table.
set -euo pipefail
cd "$(dirname "$0")/.."

STAMP=$(date -u +%Y%m%dT%H%M%SZ)
DEST=backups
mkdir -p "$DEST"
# Compose reads COMPOSE_FILE itself, so the test stack works with:
#   COMPOSE_FILE=docker-compose.yml:docker-compose.test.yml KEYCLOAK_REALM_DIR=./keycloak/generated
COMPOSE=(docker compose)

for DB in assistant keycloak; do
  FILE="$DEST/${DB}-${STAMP}.dump"
  "${COMPOSE[@]}" exec -T postgres pg_dump -U postgres -d "$DB" --format=custom --no-owner >"$FILE"
  # A dump that cannot be listed is not a backup.
  "${COMPOSE[@]}" exec -T postgres pg_restore --list <"$FILE" >/dev/null
  echo "wrote $FILE ($(wc -c <"$FILE" | tr -d ' ') bytes)"
done
chmod 600 "$DEST"/*"${STAMP}".dump
