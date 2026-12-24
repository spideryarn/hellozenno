#!/usr/bin/env bash
# The whole production release in one command. It notes which deployments are live, runs deploy.sh,
# checks the live site, then says what is live now and how to roll it back.
#
#     ./scripts/prod/release.sh [--skip-paid-check]
#
# Before the first run, see docs/plans/261224a_release_runbook.md.

set -e
cd "$(dirname "$0")/../.."
source scripts/utils/common.sh

if [ $# -gt 0 ] && [ "$*" != "--skip-paid-check" ]; then
    echo_error "Usage: ./scripts/prod/release.sh [--skip-paid-check]"
    exit 1
fi

./scripts/prod/check_ready.sh

RECORD="${BACKUP_DIR:-backup}/live_before_$(date +%y%m%d_%H%M_%S).txt"
mkdir -p "$(dirname "$RECORD")"

# The team that owns the project, as the Vercel CLI may be set to another one
team() {
    python3 -c 'import json, sys; print(json.load(open(sys.argv[1]))["orgId"])' "$1/.vercel/project.json"
}

# Prints what `vercel inspect` says about the deployment that serves a site.
# With no stdin, the CLI fails if it isn't logged in, rather than waiting for an answer.
inspect() {
    (cd "$1" && vercel inspect "$2" --scope "$(team .)" < /dev/null 2>&1)
}

deployment_id() {
    grep -oE 'dpl_[A-Za-z0-9]+' | head -1
}

# Sets OLD_ID to the live deployment's ID, or stops
note_live() {
    local details
    if ! details=$(inspect "$1" "$2"); then
        echo "$details"
        echo_error "Couldn't look up the deployment behind $2. Nothing has been changed."
        exit 1
    fi
    echo "$details" >> "$RECORD"
    OLD_ID=$(echo "$details" | deployment_id || true)
    if [ -z "$OLD_ID" ]; then
        echo "$details"
        echo_error "Vercel gave no deployment ID for $2. Nothing has been changed."
        exit 1
    fi
    echo "$2 is served by $OLD_ID"
}

# Says whether one part has changed, and how to put it back
report_part() {
    local name=$1 folder=$2 url=$3 old=$4 new
    new=$(inspect "$folder" "$url" | deployment_id || true)
    if [ "$new" = "$old" ]; then
        echo "$name: not changed, still $old"
        return
    fi
    echo "$name: ${new:-COULD NOT LOOK IT UP, so it may have changed}. Before: $old"
    echo "    To roll it back: (cd $PWD/$folder && vercel rollback $old --scope $(team "$folder"))"
}

STAGE="deploy.sh stopped"
report() {
    local status=$?
    trap - EXIT
    set +e
    echo
    print_header "Result"
    if [ $status -eq 0 ]; then
        echo_success "Released, and the live site passed its checks"
    else
        echo_error "$STAGE. See the message above, and the runbook's table of what to do"
    fi
    report_part "API" backend "$API_URL" "$OLD_API"
    report_part "Frontend" frontend "$SITE_URL" "$OLD_SITE"
    echo "The deployments from before are recorded in $RECORD"
    exit $status
}

API_URL=https://api.hellozenno.com
SITE_URL=https://www.hellozenno.com
note_live backend "$API_URL"
OLD_API=$OLD_ID
note_live frontend "$SITE_URL"
OLD_SITE=$OLD_ID
if [ "$OLD_API" = "$OLD_SITE" ]; then
    echo_error "Vercel gave the same deployment for both sites. Nothing has been changed."
    exit 1
fi

trap report EXIT
trap 'exit 130' INT TERM
./scripts/prod/deploy.sh "$@"
STAGE="Both parts are deployed, but the live site failed a check"
python3 scripts/prod/check_live_site.py
