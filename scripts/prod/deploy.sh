#!/usr/bin/env bash

# Exit on error
set -e

# Ensure we're in the project root
cd "$(dirname "$0")/../.."

# Source common variables and functions
source scripts/utils/common.sh

# --skip-paid-check is for an urgent fix while one of the AI services is down.
# --frontend-only leaves the API and the database as they are.
PREVIEW=false
SKIP_PAID_CHECK=false
FRONTEND_ONLY=false
for arg in "$@"; do
    case "$arg" in
        --preview) PREVIEW=true ;;
        --skip-paid-check) SKIP_PAID_CHECK=true ;;
        --frontend-only) FRONTEND_ONLY=true ;;
        *)
            echo_error "Unknown argument: $arg (expected --preview, --skip-paid-check or --frontend-only)"
            exit 1
            ;;
    esac
done

TIMESTAMP=$(date +"%y%m%d_%H%M")
if [[ "$PREVIEW" == "true" ]]; then
    echo_success "Starting Vercel preview deployment process... [$TIMESTAMP]"
else
    echo_success "Starting Vercel production deployment process... [$TIMESTAMP]"
fi

# Check git status once early to give immediate feedback
./scripts/git/check_git_status.sh

# Check everything else a deploy needs, before the database is migrated
./scripts/prod/check_ready.sh

# Check if vercel CLI is installed
if ! command -v vercel &> /dev/null; then
    echo_error "Vercel CLI not found. Please install it with: npm i -g vercel"
    exit 1
fi

# Check if user is logged in to Vercel
if ! vercel whoami &> /dev/null; then
    echo_error "Not logged in to Vercel. Please run 'vercel login' first."
    exit 1
fi

# Each part's script checks this too, but the frontend's only runs once the API is live
if ! check_project backend https://api.hellozenno.com || ! check_project frontend https://www.hellozenno.com; then
    echo_error "Couldn't confirm that each part goes to its own Vercel project. Nothing has been changed."
    exit 1
fi

if [[ "$FRONTEND_ONLY" == "true" ]]; then
    if [[ "$PREVIEW" == "true" ]]; then
        ./scripts/prod/deploy_frontend.sh --preview
    else
        ./scripts/prod/check_health.sh
        ./scripts/prod/deploy_frontend.sh
    fi
    exit 0
fi

# Check the AI services work with production's keys, while nothing has changed yet
if [[ "$SKIP_PAID_CHECK" == "true" ]]; then
    echo_warning "Skipping the check of the paid AI services"
elif [[ "$PREVIEW" == "false" ]] && ! python scripts/prod/check_paid_services.py; then
    echo_error "A paid AI service isn't working. Nothing has been changed."
    echo "To deploy anyway, e.g. an urgent fix while a service is down, add --skip-paid-check"
    exit 1
fi

# Sitemap generation (production only) happens inside deploy_backend.sh, not
# here. It is pinned between two ordering constraints - after the migrations,
# before anything ships - and that window only exists inside that script. See
# the call site there for the full reasoning. We just route the flags:
# --with-sitemaps tells the backend script to generate them, --skip-sitemaps
# stops the frontend script from redoing the work.
#
# These are arguments rather than exported env vars so that a stray value in
# the caller's shell can never change what a standalone run of either script
# does - in particular it can never bypass the production sitemap gate.
BACKEND_ARGS=()
FRONTEND_ARGS=()
if [[ "$PREVIEW" == "true" ]]; then
    BACKEND_ARGS+=(--preview)
    FRONTEND_ARGS+=(--preview)
else
    BACKEND_ARGS+=(--with-sitemaps)
    FRONTEND_ARGS+=(--skip-sitemaps)
fi

# 1. Deploy the API (and, for production, generate the sitemaps en route)
echo "Deploying API to Vercel..."
./scripts/prod/deploy_backend.sh "${BACKEND_ARGS[@]}"

# 2. Deploy the Frontend
echo "Deploying Frontend to Vercel..."
./scripts/prod/deploy_frontend.sh "${FRONTEND_ARGS[@]}"

if [[ "$PREVIEW" == "true" ]]; then
    echo_success "Preview deployments completed successfully!"
else
    echo_success "Both production deployments have finished"
fi
