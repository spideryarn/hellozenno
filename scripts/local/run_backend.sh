#!/usr/bin/env bash

# Set defaults
DEBUG_MODE=1
FLASK_MODE="development"

# should be run from PROJECT_ROOT, and *not* from backend/
if [ ! -f "backend/api/index.py" ]; then
    echo "Error: Not in project root"
    exit 1
fi

# Function to display usage information
function show_usage {
    echo "Usage: $0 [options]"
    echo ""
    echo "Options:"
    echo "  --help            Display this help message"
    echo ""
    echo "Environment variables:"
    echo "  FLASK_PORT        Required - Port for Flask to listen on"
    echo ""
    echo "Examples:"
    echo "  $0                      # Run in normal development mode"
}

# Refuse an occupied port, and say who is holding it.
#
# These two used to be `lsof -ti:$PORT | xargs kill -9`. On Greg's shared remote
# box the holder is very likely somebody else: 5173 is contested with another
# repo's Vite dev server, and killing it destroys an agent's work that is
# nothing to do with us. So we stop and let a person decide.
# See docs/plans/260831a_remote_box_gjd_remote_setup.md.
function require_free_port {
    local port="$1"
    local what="$2"
    local holders
    holders="$(lsof -nP -iTCP:"$port" -sTCP:LISTEN 2>/dev/null || true)"
    if [ -n "$holders" ]; then
        echo "Error: port $port is in use ($what). Refusing to kill the holder:" >&2
        echo "$holders" >&2
        echo "Stop it yourself, or use another port (e.g. FLASK_PORT=3001)." >&2
        exit 1
    fi
}

# Parse command-line arguments
while [[ $# -gt 0 ]]; do
    case "$1" in
        --help)
            show_usage
            exit 0
            ;;
        *)
            echo "Unknown option: $1"
            show_usage
            exit 1
            ;;
    esac
done

# Check if FLASK_PORT is set
if [ -z "$FLASK_PORT" ]; then
    echo "Error: FLASK_PORT environment variable is not set"
    echo ""
    show_usage
    exit 1
fi

# Flask's port must be ours, and we find that out before spending a minute on
# pip -- the old kill-the-holder line ran after the installs, which is a slow
# way to reach a decision that needs nothing installed.
require_free_port "$FLASK_PORT" "Flask"

# Install API requirements if Flask is not installed
if ! pip show flask > /dev/null 2>&1; then
    echo "Installing API requirements..."
    pip install -r backend/requirements.txt
fi

# Install gjdutils in development mode if not already installed
if ! pip show gjdutils > /dev/null 2>&1; then
    echo "Installing gjdutils in development mode..."
    pip install -e gjdutils
fi

echo "Starting Flask in development mode"
export NODE_ENV=development

# Ensure logs directory exists
mkdir -p logs

# Clear the log file
> logs/backend.log

# Run Flask with the appropriate settings and log to both file and screen using tee
FLASK_DEBUG=$DEBUG_MODE FLASK_ENV=$FLASK_MODE FLASK_APP=backend/api/index.py flask run --host=localhost --port $FLASK_PORT 2>&1 | tee logs/backend.log
