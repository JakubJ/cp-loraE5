#!/usr/bin/env bash
# Open the Web Workflow's WebSocket REPL page in your default browser.
#
# Usage: ./scripts/open_serial.sh [host]
#        host defaults to pico.local, or $PICO_HOST if set; pass the IP.

set -euo pipefail

HOST="${1:-${PICO_HOST:-pico.local}}"
URL="http://${HOST}/cp/serial/"

if command -v xdg-open >/dev/null 2>&1; then
    xdg-open "$URL"
elif command -v open >/dev/null 2>&1; then
    open "$URL"
else
    echo "Open this URL in your browser: $URL"
fi
