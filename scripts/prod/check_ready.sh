#!/usr/bin/env bash
# Checks this checkout and machine have what a deploy needs, before anything changes.
# deploy.sh runs it first. It prints no values.
#
#     ./scripts/prod/check_ready.sh [--skip-build]

set -e
cd "$(dirname "$0")/../.."
source scripts/utils/common.sh

ready=true
need() {
    echo_error "$1"
    ready=false
}

# Gitignored, so a fresh worktree has none of them. Without .vercel/project.json, the Vercel CLI
# would offer to make a new project instead of deploying to ours.
for file in .env.prod .env.local backend/.vercel/project.json frontend/.vercel/project.json; do
    [ -s "$file" ] || need "Missing $file: copy it from the main checkout"
done

if ! python -c '
import json, sys
links = [json.load(open(f"{part}/.vercel/project.json")) for part in ("backend", "frontend")]
sys.exit(not all(x["orgId"] and x["projectId"] for x in links) or links[0]["projectId"] == links[1]["projectId"])
' 2>/dev/null; then
    need "backend/ and frontend/ must each be linked to their own Vercel project"
fi

if [ -e .vercel/repo.json ]; then
    need "Remove .vercel/repo.json: the Vercel CLI would use it instead of the two project.json files"
fi

for name in DATABASE_URL CLAUDE_API_KEY OPENAI_API_KEY ELEVENLABS_API_KEY FLASK_SECRET_KEY \
    LOGS_DIR USE_LOCAL_TO_PROD SUPABASE_URL VITE_FRONTEND_URL VITE_API_URL \
    PUBLIC_SUPABASE_URL PUBLIC_SUPABASE_ANON_KEY; do
    grep -qE "^$name=.+" .env.prod 2>/dev/null || need ".env.prod has no value for $name"
done

# The migrations and sitemaps run from this virtualenv, so its versions matter
if [ -z "$VIRTUAL_ENV" ]; then
    need "No virtual environment is active"
elif ! python scripts/utils/check_requirements.py backend/requirements.txt; then
    need "Run: python -m pip install -r backend/requirements.txt"
fi

# Last, as it takes the longest
if [ "$ready" = true ] && [ "$1" != "--skip-build" ]; then
    ./scripts/prod/check_frontend_build.sh || need "The built frontend doesn't work"
fi

if [ "$ready" = false ]; then
    echo_error "Not ready to deploy. Nothing has been changed."
    exit 1
fi
echo_success "Ready to deploy $(git log -1 --format='%h %s')"
