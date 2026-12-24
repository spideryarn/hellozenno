#!/usr/bin/env bash

# Colors for terminal output
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[0;33m'
NC='\033[0m' # No Color

# These would send a script to another database or Vercel project than the one it names
unset ${!PG*} VERCEL_ORG_ID VERCEL_PROJECT_ID NOW_ORG_ID NOW_PROJECT_ID

# Function to print success messages
echo_success() {
    echo -e "${GREEN}✓ $1${NC}"
}

# Function to print error messages
echo_error() {
    echo -e "${RED}✗ $1${NC}"
}

echo_warning() {
    echo -e "${YELLOW}⚠ $1${NC}"
}

# Prints the ID of the deployment at an address, or its project's name. On failure, prints what Vercel
# said to stderr.
#   deployment_id <folder of the part> <address>
deployment_id() {
    deployment_detail "$1" "$2" 'dpl_[A-Za-z0-9]+'
}

deployment_project() {
    deployment_detail "$1" "$2" '^ *name[[:space:]]+[^[:space:]]+' | awk '{ print $2 }'
}

deployment_detail() {
    local team details found
    # The team that owns the project, as the Vercel CLI may be set to another one
    team=$(vercel_team "$1") || return 1
    details=$(vercel inspect "$2" --scope "$team" 2>&1) || { echo "$details" >&2; return 1; }
    details=$(echo "$details" | sed $'s/\x1b\\[[0-9;]*m//g') # colours
    found=$(echo "$details" | grep -oE "$3" | head -1)
    [ -n "$found" ] || { echo "$details" >&2; return 1; }
    echo "$found"
}

vercel_team() {
    python -c 'import json, sys; print(json.load(open(sys.argv[1]))["orgId"])' "$1/.vercel/project.json"
}

# Gives a site's address to a deployment that was made with --skip-domain, and waits until it has it.
# Without this, nothing deployed after a rollback goes live: Vercel then stops doing it by itself.
#   go_live <what vercel printed> <the site's address>, in the folder of the part
go_live() {
    local url new project attempt
    url=$(echo "$1" | grep -oE 'https://[^ "]+\.vercel\.app' | head -1)
    if [ -z "$url" ] || ! new=$(deployment_id . "$url"); then
        echo_error "Couldn't find the new deployment, so $2 has not changed"
        return 1
    fi
    # Vercel promotes a deployment in whichever project it is in, so a swapped project.json would put it
    # at the other part's address
    project=$(deployment_project . "$2")
    if [ -z "$project" ] || [ "$(deployment_project . "$url")" != "$project" ]; then
        echo_error "$new isn't in the project that serves $2, so nothing there has changed. Check .vercel/project.json"
        return 1
    fi
    echo "Built $new. Making it live at $2..."
    # What counts is what the address serves, whatever this says
    vercel promote "$url" --yes --scope "$(vercel_team .)" < /dev/null || echo_warning "Vercel reported a problem"
    for attempt in {1..18}; do
        if [ "$(deployment_id . "$2" 2>/dev/null)" = "$new" ]; then
            echo_success "$new is live at $2"
            return 0
        fi
        sleep 10
    done
    echo_error "$new was built, but is not live at $2. It may still become so"
    return 1
}

# Function to print section headers
print_header() {
  echo "====================================="
  echo "  $1"
  echo "====================================="
}

# Function to check if a command exists
command_exists() {
    command -v "$1" >/dev/null 2>&1
}

# Check if required commands are available
for cmd in python; do
    if ! command_exists "$cmd"; then
        echo_error "Required command '$cmd' not found"
        exit 1
    fi
done 