#!/usr/bin/env bash
# Rehearses a restore: takes a backup of MIGRATION_DATABASE_URL, restores it into an empty throwaway PostgreSQL, and proves
# that the copy holds the same rows and still keeps organizations apart. It changes nothing at the source. The backup never
# leaves this computer and is deleted at the end. Needs Docker and psql. See README.md.
set -euo pipefail

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
: "${MIGRATION_DATABASE_URL:?Set MIGRATION_DATABASE_URL to the owner connection.}"
export MIGRATION_DATABASE_URL

work="$(mktemp -d)"
copy="restore-rehearsal-$$"
finish() { docker rm -f "$copy" >/dev/null 2>&1 || true; rm -rf "$work"; }
trap finish EXIT

fingerprint() { psql "$1" -X -q -At -v ON_ERROR_STOP=1 -f "$here/checks/fingerprint.sql"; }

# The same rows before and after the backup mean that nobody wrote in between, so the backup must hold exactly them.
for attempt in 1 2 3; do
  fingerprint "$MIGRATION_DATABASE_URL" > "$work/before"
  # pg_dump must be at least as new as the server.
  docker run --rm --network host -e MIGRATION_DATABASE_URL postgres:17 sh -c \
    'pg_dump "$MIGRATION_DATABASE_URL" --format=custom --no-owner --schema=app --schema=app_migrations --schema=outreach' \
    > "$work/backup.dump"
  fingerprint "$MIGRATION_DATABASE_URL" > "$work/after"
  cmp -s "$work/before" "$work/after" && break
  [[ "$attempt" != 3 ]] || { echo "Somebody kept writing during the backup. Try again later." >&2; exit 1; }
done
echo "ok  backup taken: $(du -h "$work/backup.dump" | cut -f1), $(wc -l < "$work/before") tables"

started=$SECONDS
password="$(openssl rand -hex 16)"
docker run -d --name "$copy" -e POSTGRES_PASSWORD="$password" -p 127.0.0.1::5432 postgres:17 >/dev/null
port="$(docker port "$copy" 5432/tcp | cut -d: -f2)"
target="postgresql://postgres:$password@127.0.0.1:$port/postgres"
for _ in $(seq 60); do psql "$target" -X -c 'select 1' >/dev/null 2>&1 && break; sleep 0.5; done

# A backup holds no roles. The first migration makes app_backend with its settings, and an empty schema that must go again.
psql "$target" -X -q -v ON_ERROR_STOP=1 \
  -f "$here/../tests/db/supabase_roles.sql" \
  -f "$here/migrations/20261223000100_schema_and_roles.sql" \
  -c 'drop schema app cascade' 2> "$work/notices" || { cat "$work/notices" >&2; exit 1; }
docker exec -i "$copy" pg_restore -U postgres -d postgres --no-owner --exit-on-error --single-transaction < "$work/backup.dump"
echo "ok  restored into an empty database in $((SECONDS - started)) seconds"

fingerprint "$target" > "$work/copy"
diff "$work/before" "$work/copy" || { echo "FAILED: the copy differs from the source" >&2; exit 1; }
echo "ok  every table holds the same rows, by count and checksum"

MIGRATION_DATABASE_URL="$target" "$here/migrate.sh" verify
[[ "$(MIGRATION_DATABASE_URL="$target" "$here/migrate.sh" up)" == "up to date" ]]
echo "ok  the copy knows which migrations it has"
psql "$target" -X -q -v ON_ERROR_STOP=1 -f "$here/checks/isolation_of_a_copy.sql"
echo "all checks passed"
