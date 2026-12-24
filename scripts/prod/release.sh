#!/usr/bin/env bash
# The whole production release in one command. It notes which deployments are live, runs deploy.sh,
# checks the live site, then says what is live now and how to roll it back.
#
#     ./scripts/prod/release.sh [--skip-paid-check]
#
# Works from any folder, and never waits for an answer. Before the first run, and if it is cut off,
# see docs/plans/261224a_release_runbook.md.

set -e
SCRIPT="$(cd "$(dirname "$0")" && pwd)/$(basename "$0")"
cd "$(dirname "$SCRIPT")/../.."

if [ $# -gt 0 ] && [ "$*" != "--skip-paid-check" ]; then
    echo "Usage: ./scripts/prod/release.sh [--skip-paid-check]"
    exit 1
fi

OUT_DIR="${BACKUP_DIR:-backup}"
mkdir -p "$OUT_DIR"
OUT_DIR="$(cd "$OUT_DIR" && pwd)"

# Run the rest of this script as a second process, so that all its output also goes to a file.
# With no input, anything that would ask a question fails instead of waiting.
if [ -z "$RELEASE_LOG" ]; then
    RELEASE_LOG="$OUT_DIR/release_$(date +%y%m%d_%H%M_%S).log"
    export RELEASE_LOG
    "$SCRIPT" "$@" < /dev/null 2>&1 | tee -i "$RELEASE_LOG"
    exit "${PIPESTATUS[0]}"
fi

if [ -f .venv/bin/activate ]; then
    source .venv/bin/activate
fi
source scripts/utils/common.sh

step() {
    echo
    echo "=== $(date +%H:%M:%S) $1"
}

API_URL=https://api.hellozenno.com
SITE_URL=https://www.hellozenno.com
# One file per commit, so that running this again still knows what was live before the release
RECORD="$OUT_DIR/live_before_$(git rev-parse --short HEAD).txt"

echo "Output is also saved in $RELEASE_LOG"
step "1 of 4: Checking this checkout, and what is live now"
./scripts/prod/check_ready.sh

# The team that owns the project, as the Vercel CLI may be set to another one
team() {
    python -c 'import json, sys; print(json.load(open(sys.argv[1]))["orgId"])' "$1/.vercel/project.json"
}

# Prints the ID of the deployment that serves a site. On failure, prints what Vercel said to stderr.
live_id() {
    local details id
    details=$(vercel inspect "$2" --scope "$(team "$1")" 2>&1) || { echo "$details" >&2; return 1; }
    id=$(echo "$details" | grep -oE 'dpl_[A-Za-z0-9]+' | head -1)
    [ -n "$id" ] || { echo "$details" >&2; return 1; }
    echo "$id"
}

if [ -f "$RECORD" ]; then
    echo "This release was started before, so using what was live before that"
else
    if ! OLD_API=$(live_id backend "$API_URL") || ! OLD_SITE=$(live_id frontend "$SITE_URL"); then
        echo_error "Couldn't look up what is live. Nothing has been changed."
        echo "If Vercel says you aren't logged in, Greg needs to run: vercel login"
        exit 1
    fi
    if [ "$OLD_API" = "$OLD_SITE" ]; then
        echo_error "Vercel gave the same deployment for both sites. Nothing has been changed."
        exit 1
    fi
    echo "$OLD_API $OLD_SITE" > "$RECORD.partial"
    mv "$RECORD.partial" "$RECORD"
fi
read -r OLD_API OLD_SITE < "$RECORD"
echo "Before this release, the API was $OLD_API and the frontend was $OLD_SITE"

# Says whether one part has changed. Fails unless it has.
report_part() {
    local new
    if ! new=$(live_id "$2" "$3" 2>/dev/null); then
        echo_warning "$1: couldn't look it up, so it may or may not have changed"
        return 1
    elif [ "$new" = "$4" ]; then
        echo "$1: not changed"
        return 1
    fi
    echo "$1: new, $new"
}

PROBLEM="It was stopped before it finished"
report() {
    local status=$? changed=true
    trap - EXIT
    trap '' INT TERM HUP
    set +e
    step "Result"
    echo "To roll back, if a part below is new and is at fault:"
    echo "  API:      (cd $PWD/backend && vercel rollback $OLD_API --scope $(team backend))"
    echo "  Frontend: (cd $PWD/frontend && vercel rollback $OLD_SITE --scope $(team frontend))"
    echo
    report_part "API" backend "$API_URL" "$OLD_API" || changed=false
    report_part "Frontend" frontend "$SITE_URL" "$OLD_SITE" || changed=false
    if [ $status -eq 0 ] && [ $changed = true ]; then
        echo_success "Released, and the live site passed its checks"
    else
        [ $status -ne 0 ] || PROBLEM="The checks passed, but not every part is confirmed as new"
        echo_error "$PROBLEM"
        echo "A build that had already started can still go live, so look again before you do more."
        echo "What to do next is in docs/plans/261224a_release_runbook.md, under Deploy."
        [ $status -ne 0 ] || status=1
    fi
    echo "Log: $RELEASE_LOG"
    exit $status
}
trap report EXIT
trap 'exit 130' INT TERM HUP

step "2 of 4: Deploying. The two Vercel builds can each take several minutes, with little output"
PROBLEM="deploy.sh stopped. The reason is above"
./scripts/prod/deploy.sh "$@"
step "3 of 4: Checking the live site"
PROBLEM="Both parts were deployed, but the live site failed a check"
python scripts/prod/check_live_site.py
step "4 of 4: Checking that both parts are new"
