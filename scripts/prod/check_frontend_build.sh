#!/usr/bin/env bash
# Builds the frontend, then opens pages from the result as Vercel would run it. Takes about a minute.
# Uses no real settings, and contacts only the npm registry.

set -e
cd "$(dirname "$0")/../../frontend"
source ../scripts/utils/common.sh

LOG=$(mktemp)
trap 'rm -f "$LOG"' EXIT
try() {
    "$@" > "$LOG" 2>&1 || { cat "$LOG"; echo_error "Failed: $*"; exit 1; }
}

echo "Building the frontend, to check that its pages open..."
export PUBLIC_SUPABASE_URL=http://127.0.0.1:1 PUBLIC_SUPABASE_ANON_KEY=x VITE_API_URL=http://127.0.0.1:1
try npm ci --prefer-offline --no-audit --no-fund
try npm run build
try node --no-experimental-require-module scripts/check-server-build.js
rm -rf .svelte-kit/output .vercel/output # it has the settings above, so it must never be deployed
echo_success "The built frontend opens its pages"
