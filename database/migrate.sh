#!/usr/bin/env bash
# Applies or rolls back the migrations in order. See README.md.
set -euo pipefail

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
: "${MIGRATION_DATABASE_URL:?Set MIGRATION_DATABASE_URL to the owner connection. Never use the app_backend one.}"

db() { psql "$MIGRATION_DATABASE_URL" -X -q -v ON_ERROR_STOP=1 "$@"; }
hash_of() { sha256sum "$1" | cut -d' ' -f1; }
applied_hash() { db -At -c "select sha256 from app_migrations.applied where name = '$1'"; }

ensure_ledger() {
  db <<'SQL'
set client_min_messages = warning;
create schema if not exists app_migrations;
revoke all on schema app_migrations from public;
create table if not exists app_migrations.applied (
  name text primary key,
  sha256 text not null,
  applied_at timestamptz not null default now()
);
SQL
}

# Each file and its ledger entry share one transaction. A second runner waits, then fails on the primary key.
up() {
  local file name hash known
  for file in "$here"/migrations/*.sql; do
    name="$(basename "$file" .sql)"
    hash="$(hash_of "$file")"
    known="$(applied_hash "$name")"
    if [[ -n "$known" ]]; then
      [[ "$known" == "$hash" ]] || { echo "CHANGED after it was applied: $name. Add a new migration instead." >&2; exit 1; }
      continue
    fi
    db --single-transaction \
      -c "insert into app_migrations.applied (name, sha256) values ('$name', '$hash')" \
      -f "$file"
    echo "applied  $name"
  done
  echo "up to date"
}

down() {
  local count="$1" name file
  [[ "${APP_ENV:-}" != "production" ]] || { echo "Rollback is blocked in production. Roll forward instead." >&2; exit 1; }
  [[ "$count" =~ ^[1-9][0-9]*$ ]] || { echo "Usage: migrate.sh down <number of migrations>" >&2; exit 1; }
  while (( count-- > 0 )); do
    name="$(db -At -c 'select name from app_migrations.applied order by name desc limit 1')"
    [[ -n "$name" ]] || { echo "nothing left to roll back"; return; }
    file="$here/rollbacks/$name.down.sql"
    db --single-transaction -f "$file" -c "delete from app_migrations.applied where name = '$name'"
    echo "rolled back  $name"
  done
}

status() {
  local file name
  for file in "$here"/migrations/*.sql; do
    name="$(basename "$file" .sql)"
    if [[ -n "$(applied_hash "$name")" ]]; then echo "applied  $name"; else echo "pending  $name"; fi
  done
}

case "${1:-}" in
  up) ensure_ledger; up ;;
  down) ensure_ledger; down "${2:-}" ;;
  status) ensure_ledger; status ;;
  verify) db -f "$here/checks/verify_schema.sql" ;;
  *) echo "Usage: migrate.sh up | down <n> | status | verify" >&2; exit 1 ;;
esac
