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
    vercel_link "$1" orgId
}

vercel_link() {
    python -c 'import json, sys; print(json.load(open(sys.argv[1]))[sys.argv[2]])' "$1/.vercel/project.json" "$2"
}

# Checks that a part's folder is linked to the project that serves its address: with the two swapped,
# each part would be deployed to the other one's.
#   check_project <folder of the part> <address>
check_project() {
    local details linked serving
    details=$(vercel project inspect "$(vercel_link "$1" projectId)" --scope "$(vercel_team "$1")" 2>&1 < /dev/null) ||
        { echo "$details" >&2; return 1; }
    details=$(echo "$details" | sed $'s/\x1b\\[[0-9;]*m//g') # colours
    linked=$(echo "$details" | awk '$1 == "Name" { print $2; exit }')
    serving=$(deployment_project "$1" "$2") || return 1
    if [ -z "$linked" ] || [ "$linked" != "$serving" ]; then
        echo_error "$1/.vercel/project.json is for the project '$linked', but $2 is served by '$serving'"
        return 1
    fi
    echo "$2 is served by the project '$linked'. $(echo "$details" | grep -o 'Build Command.*' | tr -s '[:space:]' ' ')"
}

# Waits up to three minutes until an address serves a deployment
wait_until_live() {
    local attempt
    for attempt in {1..36}; do
        [ "$(deployment_id . "$2" 2>/dev/null)" = "$1" ] && return 0
        sleep 5
    done
    return 1
}

# Gives a site's address to a deployment that was made with --skip-domain, waits until it has it, then
# runs a check. If that fails twice, puts the version from before back. Always fails unless the new one
# is live and passed.
#
# Without this, nothing deployed after a rollback goes live: Vercel then stops doing it by itself.
#   go_live <what vercel printed> <the site's address> <command that checks it>, in the part's folder
go_live() {
    local url new old project team address=$2
    url=$(echo "$1" | grep -oE 'https://[^ "]+\.vercel\.app' | head -1)
    shift 2
    if [ -z "$url" ] || ! new=$(deployment_id . "$url") || ! old=$(deployment_id . "$address"); then
        echo_error "Couldn't find the new deployment or the live one, so $address has not changed"
        return 1
    fi
    # Vercel promotes a deployment in whichever project it is in
    project=$(deployment_project . "$address")
    if [ -z "$project" ] || [ "$(deployment_project . "$url")" != "$project" ]; then
        echo_error "$new isn't in the project that serves $address, so nothing there has changed. Check .vercel/project.json"
        return 1
    fi
    team=$(vercel_team .) || return 1

    echo "Built $new. Making it live at $address, instead of $old..."
    # What counts is what the address serves, whatever this says
    vercel promote "$new" --yes --scope "$team" < /dev/null || echo_warning "Vercel reported a problem"
    if ! wait_until_live "$new" "$address"; then
        echo_error "$new was built, but is not live at $address. It may still become so"
        return 1
    fi
    echo_success "$new is live at $address"

    if "$@"; then
        return 0
    fi
    echo_warning "It failed its check. Trying once more..."
    sleep 10
    if "$@"; then
        return 0
    fi

    echo_error "$new doesn't work. Putting $old back..."
    vercel rollback "$old" --yes --scope "$team" < /dev/null || echo_warning "Vercel reported a problem"
    if wait_until_live "$old" "$address"; then
        echo_success "$old is live at $address again"
    else
        echo_error "COULDN'T PUT IT BACK. Do it now, in the Vercel dashboard or with: vercel promote $old --scope $team"
    fi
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