#!/usr/bin/env bash
# Restore drill for the Compose development database.
#
# Dumps SOURCE_DB, restores the dump into a fresh database, compares exact
# row counts for every table and the migration revision, and reports timings.
# The source database is only read. The drill database is dropped at the end
# unless KEEP_DRILL_DB=1.
#
#   scripts/restore-drill.sh
#   SOURCE_DB=gisl KEEP_DRILL_DB=1 scripts/restore-drill.sh
set -euo pipefail

SOURCE_DB="${SOURCE_DB:-gisl}"
DRILL_DB="${SOURCE_DB}_restore_drill"
DB_USER="${DB_USER:-gisl}"
DUMP="$(mktemp "${TMPDIR:-/tmp}/gisl-drill.XXXXXX")"

psql_db() { docker compose exec -T -e PGOPTIONS='-c client_min_messages=warning' db psql -U "$DB_USER" -v ON_ERROR_STOP=1 -At -d "$1" -c "$2"; }

cleanup() {
  rm -f "$DUMP"
  if [[ "${KEEP_DRILL_DB:-0}" != "1" ]]; then
    psql_db postgres "DROP DATABASE IF EXISTS \"$DRILL_DB\"" >/dev/null
  fi
}
trap cleanup EXIT

ROW_COUNTS="
  SELECT table_schema || '.' || table_name || ' ' ||
         (xpath('/row/c/text()',
                query_to_xml(format('SELECT count(*) AS c FROM %I.%I', table_schema, table_name),
                             false, true, '')))[1]::text
  FROM information_schema.tables
  WHERE table_type = 'BASE TABLE'
    AND table_schema NOT IN ('pg_catalog', 'information_schema')
  ORDER BY 1"

now() { python3 -c 'import time; print(time.time())'; }
elapsed() { python3 -c "print(f'{$2 - $1:.1f}s')"; }

echo "Source database: $SOURCE_DB"
t0=$(now)
docker compose exec -T db pg_dump -U "$DB_USER" -d "$SOURCE_DB" --format=custom > "$DUMP"
t1=$(now)
echo "Dump:    $(elapsed "$t0" "$t1"), $(du -h "$DUMP" | cut -f1)"

psql_db postgres "DROP DATABASE IF EXISTS \"$DRILL_DB\"" >/dev/null
psql_db postgres "CREATE DATABASE \"$DRILL_DB\"" >/dev/null
docker compose exec -T db pg_restore -U "$DB_USER" -d "$DRILL_DB" --no-owner --exit-on-error < "$DUMP"
t2=$(now)
echo "Restore: $(elapsed "$t1" "$t2")"

source_counts="$(psql_db "$SOURCE_DB" "$ROW_COUNTS")"
drill_counts="$(psql_db "$DRILL_DB" "$ROW_COUNTS")"
echo "Tables:  $(grep -c . <<<"$source_counts" || true)"

if [[ "$source_counts" != "$drill_counts" ]]; then
  echo "FAIL  row counts differ"
  diff <(echo "$source_counts") <(echo "$drill_counts") || true
  exit 1
fi
echo "ok    row counts match"
echo "$source_counts" | sed 's/^/      /'

source_rev="$(psql_db "$SOURCE_DB" "SELECT version_num FROM alembic_version")"
drill_rev="$(psql_db "$DRILL_DB" "SELECT version_num FROM alembic_version")"
if [[ "$source_rev" != "$drill_rev" ]]; then
  echo "FAIL  schema revision $drill_rev, expected $source_rev"
  exit 1
fi
echo "ok    schema revision $drill_rev"
echo "Total:   $(elapsed "$t0" "$(now)")"
