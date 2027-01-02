#!/bin/bash
# Use the screenshot worker's browser. Only --stage-local can install system libraries.
set -eu

python=${PYTHON:-python3}
root="$(cd "$(dirname "$0")/.." && pwd)"
requirements="$root/requirements-browser.txt"
mode=${1:-install}

# On a Pi, /tmp can be a small RAM disk. Never use it for browser archives.
work=$(mktemp -d "$HOME/.scoreboard-browser.XXXXXXXX")
trap 'rm -rf "$work"' EXIT
export TMPDIR="$work"

check_browser() {
    "$python" -c '
from playwright.sync_api import sync_playwright
with sync_playwright() as p:
    p.chromium.launch(headless=True).close()
'
}

case "$mode" in
    --check) check_browser; exit ;;
    --stage|--stage-local)
        # Fetch the matching shell before replacing a working Python client.
        if "$python" -c '
from importlib.metadata import version
from pathlib import Path
import sys
sys.exit(Path(sys.argv[1]).read_text().strip() != "playwright==" + version("playwright"))
' "$requirements"; then
            if [ "$mode" = --stage-local ] && ! check_browser 2>/dev/null; then
                "$python" -m playwright install-deps chromium
            fi
            exit 0
        fi
        "$python" -m pip install --target "$work/client" -r "$requirements" --quiet
        export PYTHONPATH="$work/client"
        export PLAYWRIGHT_SKIP_BROWSER_GC=1
        ;;
    install) ;;
    *) echo "Usage: $0 [--stage|--stage-local|--check]" >&2; exit 2 ;;
esac

"$python" -m playwright install --only-shell chromium
if [ "$mode" = --stage-local ] && ! check_browser 2>/dev/null; then
    "$python" -m playwright install-deps chromium
    check_browser
elif [ "$mode" = --stage ]; then
    check_browser || exit 15
fi
