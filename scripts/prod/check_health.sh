#!/usr/bin/env bash
# Checks the production API is up and can reach its database. Tries for about a minute.

set -e
source "$(dirname "$0")/../utils/common.sh"

URL="${1:-https://api.hellozenno.com}/sys/health-check"

for attempt in 1 2 3 4 5 6; do
    # -f makes an error status fail. The status is compared exactly, as "unhealthy" contains "healthy".
    if curl -fsS --max-time 10 "$URL" | python -c '
import json, sys
health = json.load(sys.stdin)
sys.exit(not (health["status"] == "healthy" and health["database"]["connected"] is True))
' 2>/dev/null; then
        echo_success "API health check passed: $URL"
        exit 0
    fi
    echo_warning "Not healthy yet (try $attempt of 6)"
    [ "$attempt" = 6 ] || sleep 10
done

echo_error "API health check failed: $URL"
exit 1
