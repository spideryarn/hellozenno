#!/usr/bin/env bash
# Restores a backup into a throwaway local Postgres, and compares the row count of each of our tables,
# and of the logins, with the backup file. Contacts nothing. Usage: scripts/prod/check_backup.sh backup/production_backup_....sql

set -e
source "$(dirname "$0")/../utils/common.sh"
FILE="$1"
[ -s "$FILE" ] || { echo_error "No such backup: $FILE"; exit 1; }
tail -n 20 "$FILE" | grep -q "PostgreSQL database dump complete" || { echo_error "The backup is cut short: $FILE"; exit 1; }
unset ${!PG*} # a PGHOSTADDR, say, would send the restore to another database

DIR="$(mktemp -d /tmp/hz_restore.XXXXXX)"
trap 'pg_ctl -D "$DIR/data" -m immediate stop >/dev/null 2>&1 || true; rm -rf "$DIR"' EXIT
initdb -D "$DIR/data" -U postgres -A trust -E UTF8 --locale=C >/dev/null
# No network port: it is reached only through a socket in $DIR
pg_ctl -D "$DIR/data" -o "-k $DIR -c listen_addresses=''" -l "$DIR/log" -w start >/dev/null
db() { psql -X -q -h "$DIR" -U postgres -d postgres "$@"; }

# Supabase's own roles and extensions don't exist here, so some errors are expected. What matters
# is that our tables and their rows come back.
for role in $(grep -oE '(OWNER TO|TO|FOR ROLE) "?[a-z_]+"?;?$' "$FILE" | sed -E 's/.* //; s/[";]//g' | sort -u); do
    db -c "CREATE ROLE \"$role\"" >/dev/null 2>&1 || true
done
db -f "$FILE" >/dev/null 2>"$DIR/errors" || true
echo "Restored, with $(grep -c ERROR "$DIR/errors" || true) errors (expected: missing Supabase extensions, and settings from a newer pg_dump)"

# Rows of each of our tables, and the logins, in the file: the lines between its COPY and the closing \.
awk '/^COPY (public\.|auth\.users )/ {t=$2; gsub(/"/, "", t); n=0; next}
     t && /^\\\.$/ {print t, n; t=""; next}
     t {n++}' "$FILE" | sort > "$DIR/expected"
for table in public.lemma public.sentence public.sourcefile auth.users; do
    grep -q "^$table " "$DIR/expected" || { echo_error "The backup has no $table"; exit 1; }
done

bad=0
while read -r table expected; do
    actual=$(db -At -c "SELECT count(*) FROM $table" 2>/dev/null || echo missing)
    if [ "$actual" = "$expected" ]; then
        echo "  $table: $actual"
    else
        echo_error "$table: $actual restored, $expected in the backup"
        bad=1
    fi
done < "$DIR/expected"
if [ "$bad" = 1 ]; then
    grep ERROR "$DIR/errors" | sort | uniq -c | sort -rn | head -20
    exit 1
fi
echo_success "Every row of every table was restored"
