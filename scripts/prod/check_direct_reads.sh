#!/usr/bin/env bash
# Checks that the website can still read its five tables straight from Supabase, as a logged-out reader's
# browser does. Our API reads them another way, so its health says nothing about this. Reads one ID each.

set -eo pipefail
cd "$(dirname "$0")/../.."
source scripts/utils/common.sh
unset PUBLIC_SUPABASE_URL PUBLIC_SUPABASE_ANON_KEY
source .env.prod

for table in lemma wordform sentence phrase sourcedir; do
    # An empty list is what row-level security gives to someone who may not read any row
    if ! curl -fsS --max-time 20 --retry 2 -H "apikey: $PUBLIC_SUPABASE_ANON_KEY" \
        "$PUBLIC_SUPABASE_URL/rest/v1/$table?select=id&limit=1" |
        python -c 'import json, sys; json.load(sys.stdin)[0]["id"]' 2>/dev/null; then
        echo_error "The website can't read '$table', so its lists may be empty"
        echo "See 'The website can't read' in docs/plans/261224a_release_runbook.md"
        exit 1
    fi
done
echo_success "The website can read its five tables"
