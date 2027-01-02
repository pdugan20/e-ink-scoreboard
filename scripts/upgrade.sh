#!/bin/bash
# E-Ink Scoreboard - Upgrade Script
#
# Updates an existing installation to the latest version.
# Pulls code, reinstalls dependencies, and restarts services.
#
# Usage:
#   ./scripts/upgrade.sh          # Upgrade to latest
#   ./scripts/upgrade.sh --help   # Show usage

set -e

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
VENV_PATH="$HOME/.virtualenvs/pimoroni"
WEB=false
if [ "${1:-}" = "--web" ]; then
    WEB=true
fi

# Handle --help flag
if [ "${1:-}" = "--help" ]; then
    echo "E-Ink Scoreboard - Upgrade Script"
    echo ""
    echo "Usage: ./scripts/upgrade.sh"
    echo ""
    echo "Steps performed:"
    echo "  1. Pull latest code from git"
    echo "  2. Update Python dependencies and Playwright browser"
    echo "  3. Re-install service files and sudoers rules"
    echo "  4. Run installation verification"
    echo "  5. Restart services"
    echo ""
    echo "Your configuration (config.js, eink_config.json) is preserved."
    exit 0
fi

echo ""
echo "E-Ink Scoreboard - Upgrade"
echo "===================================="
echo ""

cd "$PROJECT_DIR"

# ── Step 1: Pull latest code ─────────────────────────────────────────

echo "[Step 1/5] Pulling latest code..."

BEFORE=$(git rev-parse HEAD)
git fetch origin main:refs/remotes/origin/main
TARGET=$(git rev-parse --verify 'refs/remotes/origin/main^{commit}')
if [ "$WEB" = true ]; then
    if [ "$TARGET" != "${2:-}" ]; then
        echo "[ERROR] Available version changed. Check for updates again." >&2
        exit 12
    fi
    # Uncommitted application code would make the version check misleading.
    if ! git diff --quiet HEAD -- src scripts services 'requirements*.txt' \
        ':(exclude)src/eink_config.json' ':(exclude)src/static/js/config.js'; then
        echo "[ERROR] Local code changes prevent an automatic update." >&2
        exit 14
    fi
    # The web service can restart units but cannot install new system files.
    if ! git diff --quiet "$BEFORE" "$TARGET" -- services ||
       ! git diff --quiet "${3:-$BEFORE}" "$TARGET" -- services; then
        echo "[ERROR] Service changes require running scripts/upgrade.sh on the Pi." >&2
        exit 13
    fi
fi
# Check dependencies for Playwright's Node runtime and Python's ZoneInfo.
if command -v dpkg-query &>/dev/null; then
    missing=()
    for package in libatomic1 tzdata; do
        if ! dpkg-query -W -f='${db:Status-Status}' "$package" 2>/dev/null | grep -qx installed; then
            missing+=("$package")
        fi
    done
    if [ "${#missing[@]}" -gt 0 ]; then
        if [ "$WEB" = true ]; then
            echo "[ERROR] Run scripts/upgrade.sh locally to install ${missing[*]}." >&2
            exit 15
        fi
        sudo apt-get install -y "${missing[@]}"
    fi
fi
python=python3
if [ -x "$VENV_PATH/bin/python" ]; then
    python="$VENV_PATH/bin/python"
fi
PYTHONPATH=src "$python" -m config.upgrade_checkout "$TARGET"
AFTER=$(git rev-parse HEAD)

if [ "$BEFORE" = "$AFTER" ]; then
    echo "[SUCCESS] Already up to date"
else
    echo "[SUCCESS] Updated from ${BEFORE:0:7} to ${AFTER:0:7}"
    echo ""
    echo "Changes:"
    git log --oneline "$BEFORE..$AFTER" | head -20
fi

# ── Step 2: Update dependencies ──────────────────────────────────────

echo ""
echo "[Step 2/5] Updating dependencies..."

if [ -x "$VENV_PATH/bin/python" ]; then
    source "$VENV_PATH/bin/activate"
    export PYTHON="$VENV_PATH/bin/python"
    stage=--stage-local
    if [ "$WEB" = true ]; then stage=--stage; fi
    /bin/bash "$SCRIPT_DIR/install-browser.sh" "$stage"
    pip install -r requirements.txt --quiet
    echo "[SUCCESS] Python packages updated"
    /bin/bash "$SCRIPT_DIR/install-browser.sh"
    echo "[SUCCESS] Chromium headless shell installed"
else
    echo "[WARN] Virtual environment not found -- run install.sh first"
fi

# ── Step 3: Update service files ─────────────────────────────────────

echo ""
echo "[Step 3/5] Updating service files..."

if [ "$WEB" = true ]; then
    echo "[INFO] Service files unchanged"
elif command -v systemctl &>/dev/null; then
    USER_NAME=$(whoami)

    # Re-template all three service files to pick up any changes
    for svc_file in sports-server sports-display sports-watchdog; do
        if [ -f "services/${svc_file}.service" ]; then
            sed -e "s|{{USER}}|$USER_NAME|g" \
                -e "s|{{PROJECT_DIR}}|$PROJECT_DIR|g" \
                -e "s|{{VENV_PATH}}|$VENV_PATH|g" \
                "services/${svc_file}.service" | sudo tee "/etc/systemd/system/${svc_file}.service" > /dev/null
            echo "[SUCCESS] Updated ${svc_file}.service"
        fi
    done

    # Update sudoers rules
    if [ -f "services/scoreboard-sudoers" ]; then
        sed -e "s|{{USER}}|$USER_NAME|g" \
            services/scoreboard-sudoers | sudo tee /etc/sudoers.d/scoreboard > /dev/null
        sudo chmod 0440 /etc/sudoers.d/scoreboard
        if sudo visudo -c -f /etc/sudoers.d/scoreboard &>/dev/null; then
            echo "[SUCCESS] Updated sudoers rules"
        else
            echo "[ERROR] Invalid sudoers rule -- removing to prevent lockout"
            sudo rm -f /etc/sudoers.d/scoreboard
        fi
    fi

    sudo systemctl daemon-reload
else
    echo "[INFO] systemctl not available -- restart services manually"
fi

# ── Step 4: Verify before restarting anything ────────────────────────

echo ""
echo "[Step 4/5] Verifying installation..."
"$SCRIPT_DIR/verify-installation.sh" --quick

# ── Step 5: Restart services ─────────────────────────────────────────

echo ""
echo "[Step 5/5] Restarting services..."

if command -v systemctl &>/dev/null; then
    # The API must finish verifying HEAD before restarting its own unit.
    # Requires=sports-server.service restarts the display with the server.
    if [ "$WEB" = true ]; then
        services=(sports-watchdog)
    else
        services=(sports-server sports-display sports-watchdog)
    fi
    for svc in "${services[@]}"; do
        if systemctl is-active "${svc}.service" &>/dev/null; then
            sudo systemctl restart "${svc}.service"
            echo "[SUCCESS] Restarted ${svc}.service"
        else
            echo "[INFO] ${svc}.service not running (start manually if needed)"
        fi
    done
else
    echo "[INFO] systemctl not available -- restart services manually"
fi

if [ "$WEB" = true ]; then
    echo "[SUCCESS] Verified update. Waiting for web server restart."
else
    echo "[SUCCESS] Upgrade complete!"
fi
