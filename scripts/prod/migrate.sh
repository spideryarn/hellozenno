#!/usr/bin/env bash

# Migrates the production database. With --dry-run, only lists what would run. With --undo-last, undoes
# the last migration that ran, instead.

# Exit on error
set -e

# Get the absolute path to the project root, regardless of where the script is called from
PROJECT_ROOT="$(cd "$(dirname "$0")/../.." && pwd)"

# Source common variables and functions
source "$PROJECT_ROOT/scripts/utils/common.sh"

# Source environment variables from .env.prod
if [ -f "$PROJECT_ROOT/.env.prod" ]; then
    echo "Loading environment variables from .env.prod..."
    # Without this, a mistake in the file could leave us migrating whichever database the shell names
    unset DATABASE_URL
    set -a # so that Python sees them too
    source "$PROJECT_ROOT/.env.prod"
    set +a
    [ -n "$DATABASE_URL" ] || { echo_error "No DATABASE_URL in .env.prod"; exit 1; }
else
    echo_error "Missing .env.prod file"
    exit 1
fi

echo "Running migrations on Vercel database..."

# Always run from the backend directory
cd "$PROJECT_ROOT/backend"

# Run migrations with environment variables properly set
if [ "$*" = "--undo-last" ]; then
    VERCEL=1 python -m utils.migrate rollback
    exit
fi
VERCEL=1 python -m utils.migrate migrate "$@"

echo_success "Finished: migrate $*" 