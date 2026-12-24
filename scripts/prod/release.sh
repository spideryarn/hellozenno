#!/usr/bin/env bash
# The whole production release in one command. It notes which deployments are live, runs deploy.sh,
# checks the live site, then says what is live now and how to roll it back.
#
#     ./scripts/prod/release.sh [--skip-paid-check | --frontend-only]
#
# --frontend-only leaves the API and the database as they are: to finish a release that deployed only
# the API, or to fix only the frontend.
#
# Works from any folder, and never waits for an answer. Before the first run, and if it is cut off,
# see docs/plans/261224a_release_runbook.md.

set -e
SCRIPT="$(cd "$(dirname "$0")" && pwd)/$(basename "$0")"
cd "$(dirname "$SCRIPT")/../.."

RELEASE_LOG=""
if [ "$1" = "--logging-to" ]; then # only this script uses this, to call itself
    RELEASE_LOG=$2
    shift 2
fi
case "$*" in
    "" | --skip-paid-check) FRONTEND_ONLY=false ;;
    --frontend-only) FRONTEND_ONLY=true ;;
    *)
        echo "Usage: ./scripts/prod/release.sh [--skip-paid-check | --frontend-only]"
        exit 1
        ;;
esac

OUT_DIR="${BACKUP_DIR:-backup}"
mkdir -p "$OUT_DIR"
OUT_DIR="$(cd "$OUT_DIR" && pwd)"

# Run the rest of this script as a second process, so that all its output also goes to a file.
# With no input, anything that would ask a question fails instead of waiting.
if [ -z "$RELEASE_LOG" ]; then
    RELEASE_LOG="$OUT_DIR/release_$(date +%y%m%d_%H%M_%S).log"
    PYTHONUNBUFFERED=1 "$SCRIPT" --logging-to "$RELEASE_LOG" "$@" < /dev/null 2>&1 | tee -i "$RELEASE_LOG"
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

# Killing the command that started this may leave this part running, so never run two at once. This
# script and everything it starts keep file 9 open, and the lock lasts until all of them have ended.
exec 9>> "$OUT_DIR/release.lock"
if ! python -c 'import fcntl; fcntl.flock(9, fcntl.LOCK_EX | fcntl.LOCK_NB)' 2>/dev/null; then
    echo_error "Another release is still running. Follow the newest release_....log in $OUT_DIR"
    exit 1
fi

step "1 of 4: Checking this checkout, and what is live now"
./scripts/prod/check_ready.sh --skip-build # deploy.sh checks the build

if ! OLD_API=$(deployment_id backend "$API_URL") || ! OLD_SITE=$(deployment_id frontend "$SITE_URL"); then
    echo_error "Couldn't look up what is live. Nothing has been changed."
    echo "If Vercel says you aren't logged in, Greg needs to run: vercel login"
    exit 1
fi
if [ "$OLD_API" = "$OLD_SITE" ]; then
    echo_error "Vercel gave the same deployment for both sites. Nothing has been changed."
    exit 1
fi
if ! check_project backend "$API_URL" || ! check_project frontend "$SITE_URL"; then
    echo_error "Couldn't confirm that each part goes to its own Vercel project. Nothing has been changed."
    exit 1
fi
if [ ! -f "$RECORD" ]; then
    echo "$OLD_API $OLD_SITE" > "$RECORD.partial"
    mv "$RECORD.partial" "$RECORD"
elif read -r RECORD_API RECORD_SITE < "$RECORD" && [ "$RECORD_SITE" != "$OLD_SITE" ] ||
    { [ $FRONTEND_ONLY = false ] && [ "$RECORD_API" != "$OLD_API" ]; }; then
    # Deploying a part again would put the version from before out of reach of a rollback
    echo_error "An earlier run of this release got part way, so this one has changed nothing."
    echo "Live before the release: $(cat "$RECORD")"
    echo "Live now:                $OLD_API $OLD_SITE"
    echo "If only the first of the two has changed, finish with:"
    printf '  BACKUP_DIR=%q %q --frontend-only\n' "$OUT_DIR" "$SCRIPT"
    echo "To roll back instead, see docs/plans/261224a_release_runbook.md"
    exit 1
fi
echo "Live now: the API is $OLD_API and the frontend is $OLD_SITE"

# Says whether one part has changed. Fails unless it has.
report_part() {
    local new
    if ! new=$(deployment_id "$2" "$3" 2>/dev/null); then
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
    if [ $FRONTEND_ONLY = false ]; then
        echo "  API:      (cd $PWD/backend && vercel rollback $OLD_API --scope $(vercel_team backend))"
    fi
    echo "  Frontend: (cd $PWD/frontend && vercel rollback $OLD_SITE --scope $(vercel_team frontend))"
    echo
    if [ $FRONTEND_ONLY = false ]; then
        report_part "API" backend "$API_URL" "$OLD_API" || changed=false
    fi
    report_part "Frontend" frontend "$SITE_URL" "$OLD_SITE" || changed=false
    if [ $status -eq 0 ] && [ $changed = true ]; then
        echo_success "Released, and the live site passed its checks"
    else
        [ $status -ne 0 ] || PROBLEM="The checks passed, but not everything is confirmed as new"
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
PROBLEM="The deploy finished, but the live site failed a check"
if [ $FRONTEND_ONLY = true ]; then
    python scripts/prod/check_live_site.py --any-api
else
    python scripts/prod/check_live_site.py
fi
step "4 of 4: Checking that what was deployed is live"
