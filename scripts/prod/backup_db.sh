#!/usr/bin/env bash
# Backs up the production database, to backup/ or $BACKUP_DIR. See check_backup.sh to test the result.

set -e
set -o pipefail
umask 077 # it holds people's email addresses

cd "$(dirname "$0")/../.."
source scripts/utils/common.sh
source .env.prod
unset ${!PG*} # a PGHOSTADDR, say, would back up another database

BACKUP_DIR="${BACKUP_DIR:-backup}"
BACKUP_FILE="$BACKUP_DIR/production_backup_$(date +%y%m%d_%H%M_%S).sql"
mkdir -p "$BACKUP_DIR"

# Port 6543 hands each transaction to whichever connection is free. pg_dump's session settings
# (e.g. an empty search_path) would get lost, or be left behind for the live app. Port 5432 on the
# same host gives pg_dump a connection of its own.
BACKUP_URL="${DATABASE_URL/:6543\//:5432/}"

echo "Backing up the production database to $BACKUP_FILE"
# Named .partial until complete, so that a failed backup can't be mistaken for a good one
pg_dump "$BACKUP_URL" > "$BACKUP_FILE.partial"
if ! tail -n 20 "$BACKUP_FILE.partial" | grep -q "PostgreSQL database dump complete"; then
    echo_error "The backup is incomplete: $BACKUP_FILE.partial"
    exit 1
fi
mv "$BACKUP_FILE.partial" "$BACKUP_FILE"

echo_success "Backup created: $BACKUP_FILE ($(du -h "$BACKUP_FILE" | cut -f1 | tr -d ' '))"
