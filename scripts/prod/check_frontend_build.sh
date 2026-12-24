#!/usr/bin/env bash
# Builds the frontend, which also opens pages from the result as Vercel would run it. Takes a minute or
# two. Vercel does the same, but only after the database and the API have changed.
# Uses no real settings, and contacts only the npm registry.

set -e
cd "$(dirname "$0")/../../frontend"
source ../scripts/utils/common.sh

LOG=$(mktemp)
trap 'rm -f "$LOG"' EXIT
trap 'exit 130' INT TERM HUP
try() {
    "$@" > "$LOG" 2>&1 || { cat "$LOG"; echo_error "Failed: $*"; exit 1; }
}

echo "Building the frontend, to check that its pages open..."
export PUBLIC_SUPABASE_URL=http://127.0.0.1:1 PUBLIC_SUPABASE_ANON_KEY=x VITE_API_URL=http://127.0.0.1:1
try npm ci --prefer-offline --no-audit --no-fund
# The build has the settings above, so it must never be deployed
trap 'rm -rf "$LOG" .svelte-kit/output .vercel/output' EXIT
try npm run build # it ends with check-server-build.js
echo_success "The built frontend opens its pages"
