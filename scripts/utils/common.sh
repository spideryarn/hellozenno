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

# Prints the ID of the deployment at an address, and its project's name. On failure, prints what
# Vercel said to stderr.
#   deployment_info <folder of the part> <address>
deployment_info() {
    local team details id project
    # The team that owns the project, as the Vercel CLI may be set to another one
    team=$(vercel_team "$1") || return 1
    details=$(vercel inspect "$2" --scope "$team" 2>&1) || { echo "$details" >&2; return 1; }
    details=$(echo "$details" | sed $'s/\x1b\\[[0-9;]*m//g') # colours
    id=$(echo "$details" | grep -oE 'dpl_[A-Za-z0-9]+' | head -1)
    project=$(echo "$details" | awk '$1 == "name" { print $2; exit }')
    [ -n "$id" ] && [ -n "$project" ] || { echo "$details" >&2; return 1; }
    echo "$id $project"
}

deployment_id() {
    local info
    info=$(deployment_info "$1" "$2") || return 1
    echo "${info% *}"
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
    local details linked serving file
    for file in "$1/.vercel/repo.json" "$1/../.vercel/repo.json"; do
        if [ -e "$file" ]; then
            echo_error "Remove $file: the Vercel CLI would use it instead of project.json"
            return 1
        fi
    done
    details=$(vercel project inspect "$(vercel_link "$1" projectId)" --scope "$(vercel_team "$1")" 2>&1 < /dev/null) ||
        { echo "$details" >&2; return 1; }
    details=$(echo "$details" | sed $'s/\x1b\\[[0-9;]*m//g') # colours
    linked=$(echo "$details" | awk '$1 == "Name" { print $2; exit }')
    serving=$(deployment_info "$1" "$2") || return 1
    serving=${serving#* }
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

# Prints the ID of what an address serves now, trying a few times
now_live() {
    local attempt
    for attempt in 1 2 3; do
        deployment_id . "$1" 2>/dev/null && return 0
        sleep 5
    done
    echo "an unknown version"
}

# Gives a site's address to a deployment that was made with --skip-domain, waits until it has it, then
# runs a check. If that fails, puts the version from before back. Always fails unless the new one is
# live and passed. The check should try again by itself, as one failure may mean nothing. If it returns
# 3, the new one stays, for a person to decide.
#
# Without this, nothing deployed after a rollback goes live: Vercel then stops doing it by itself.
#   go_live <what vercel printed> <the site's address> <command that checks it>, in the part's folder
go_live() {
    local url new old new_project old_project team status now promoted=true address=$2
    url=$(echo "$1" | grep -oE 'https://[^ "]+\.vercel\.app' | head -1)
    shift 2
    if [ -z "$url" ] || ! new=$(deployment_info . "$url") || ! old=$(deployment_info . "$address"); then
        echo_error "Couldn't find the new deployment or the live one, so $address has not changed"
        return 1
    fi
    # Vercel promotes a deployment in whichever project it is in
    read -r new new_project <<< "$new"
    read -r old old_project <<< "$old"
    if [ "$new_project" != "$old_project" ]; then
        echo_error "$new isn't in the project that serves $address, so nothing there has changed. Check .vercel/project.json"
        return 1
    fi
    team=$(vercel_team .) || return 1

    echo "Built $new. Making it live at $address, instead of $old..."
    vercel promote "$new" --yes --scope "$team" < /dev/null || { promoted=false; echo_warning "Vercel reported a problem"; }
    if ! wait_until_live "$new" "$address"; then
        echo_error "$new was built, but is not live at $address. It may still become so"
        return 1
    fi
    echo_success "$new is live at $address"

    status=0
    "$@" || status=$?
    # Someone may have made another version live since, and that one must stay
    now=$(now_live "$address")
    if [ "$now" != "$new" ]; then
        echo_error "$address now has $now instead of $new, so nothing was put back. Before this it was $old"
        return 1
    fi
    if [ $status -eq 0 ] && [ $promoted = false ]; then
        # It says so if it was only slow, but also if it couldn't move every address
        echo_error "$new is live at $address and works, but Vercel reported a problem, shown above. Check the project's other addresses"
        return 1
    fi
    [ $status -ne 0 ] || return 0
    if [ $status -eq 3 ]; then
        echo_error "$new failed its check, or couldn't be checked: see above. It is STILL LIVE at $address"
        echo "To put the old one back: (cd $PWD && vercel rollback $old --scope $team)"
        return 1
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