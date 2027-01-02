#!/bin/bash
# Interactive configuration for E-Ink Scoreboard
#
# Usage:
#   ./scripts/configure.sh          # Interactive configuration
#   ./scripts/configure.sh --help   # Show usage

set -e

# Change to project root directory (go up from scripts/ to project root)
cd "$(dirname "$0")/.."

# Handle --help flag
if [ "${1:-}" = "--help" ]; then
    echo "E-Ink Scoreboard - Configuration Script"
    echo ""
    echo "Usage: ./scripts/configure.sh"
    echo ""
    echo "Interactively configures your scoreboard preferences:"
    echo "  - Favorite MLB teams"
    echo "  - Display timezone"
    echo "  - Refresh interval"
    echo "  - Display theme"
    echo "  - Team news screensaver"
    echo "  - Admin password for web settings panel"
    echo ""
    echo "Configuration is saved to:"
    echo "  - src/static/js/config.js"
    echo "  - src/eink_config.json"
    exit 0
fi

echo "E-Ink Scoreboard Configuration"
echo "====================================="
echo ""

# Use the same dependencies as the running scoreboard.
python=python3
if [ -x "$HOME/.virtualenvs/pimoroni/bin/python" ]; then
    python="$HOME/.virtualenvs/pimoroni/bin/python"
elif [ -x venv/bin/python ]; then
    python=venv/bin/python
fi

echo " Choose your favorite MLB teams (will appear first when playing):"
echo ""
echo " 1) None"
PYTHONPATH=src "$python" - <<'PYSETUP'
from api.config_api import TEAM_NAMES

for number, name in enumerate(TEAM_NAMES, start=2):
    if number in (2, 17):
        print("American League" if number == 2 else "National League")
    print(f"{number:2}) {name}")
PYSETUP
echo ""
read -p "Enter choices separated by commas (e.g., 2,16,22 or 1 for none): " team_choices

echo ""
echo " Choose your timezone:"
echo ""
echo " 1) US/Eastern (New York)        5) US/Mountain (Denver)"
echo " 2) US/Central (Chicago)         6) US/Pacific (Los Angeles)"
echo " 3) US/Arizona (Phoenix)         7) Canada/Eastern (Toronto)"
echo " 4) US/Hawaii (Honolulu)         8) Other (enter manually)"
echo ""

read -p "Enter choice (1-8): " tz_choice

if [ "$tz_choice" = "8" ]; then
    read -p "Enter timezone (e.g., Europe/London): " custom_tz
fi

echo ""
echo " Choose refresh interval:"
echo ""
echo " 1) 360 seconds (6 minutes) - Default, good for active game times"
echo " 2) 900 seconds (15 minutes) - Balanced for general use"
echo " 3) 1800 seconds (30 minutes) - Conservative, preserves display life"
echo ""

read -p "Enter choice (1-3): " interval_choice

echo ""
echo " Choose display theme:"
echo ""
echo " 1) Default - Clean with colorful team logos"
echo " 2) Team Colors - Dynamic backgrounds with both team's colors"
echo " 3) MLB Scoreboard - Classic scoreboard appearance"
echo ""

read -p "Enter choice (1-3): " theme_choice

echo ""
echo " Enable team news screensaver?"
echo ""
echo "When no games are scheduled, the display can show news articles"
echo "from your favorite team instead of a blank 'no games' message."
echo ""
echo " 1) Yes - Show team news when no games (recommended)"
echo " 2) No - Show standard 'no games scheduled' message"
echo ""

read -p "Enter choice (1-2): " screensaver_choice

# Apply the entire selection in one transaction. Leave all existing
# settings alone when input stops midway or a choice is invalid.
PYTHONPATH=src "$python" - "$team_choices" "$tz_choice" "${custom_tz:-}" \
    "$interval_choice" "$theme_choice" "$screensaver_choice" <<'PYSETUP'
import sys
from api.config_api import TEAM_NAMES, save_settings, validate_config

choices, zone, custom, interval, theme, screensaver = sys.argv[1:]
teams = {str(i): name for i, name in enumerate(TEAM_NAMES, start=2)}
zones = {
    "1": "America/New_York", "2": "America/Chicago", "3": "America/Phoenix",
    "4": "Pacific/Honolulu", "5": "America/Denver", "6": "America/Los_Angeles",
    "7": "America/Toronto", "8": custom,
}
try:
    favorites = [] if choices.strip() in ("", "1") else [teams[n.strip()] for n in choices.split(",")]
    changes = {
        "favorite_teams": favorites,
        "timezone": zones[zone or "1"],
        "refresh_interval": {"1": 360, "2": 900, "3": 1800}[interval or "1"],
        "theme": {"1": "default", "2": "team_colors", "3": "mlb_scoreboard"}[theme or "1"],
        "screensaver_mode": {"1": "no_games", "2": "off"}[screensaver or "1"],
    }
except KeyError as error:
    sys.exit(f"Invalid choice {error}. Settings were left unchanged.")
errors = validate_config(changes)
if errors:
    sys.exit("\n".join(errors))
save_settings(changes)
print("[SUCCESS] Saved scoreboard settings")
PYSETUP

echo ""
echo " Set admin password for the web settings panel?"
echo ""
echo "An admin password prevents unauthorized changes to your scoreboard"
echo "settings from the local network. The display page remains public."
echo ""
echo " 1) Generate a random password (recommended)"
echo " 2) Set a custom password"
echo " 3) Skip - No password (open access)"
echo ""

read -p "Enter choice (1-3): " pw_choice

PASSWORD_FILE="src/.admin_password"

case $pw_choice in
    1)
        # Generate random 12-character password
        admin_password=$(python3 -c "import secrets; print(secrets.token_urlsafe(9))")
        python3 -c "
import hashlib, secrets
password = '$admin_password'
salt = secrets.token_hex(16)
h = hashlib.sha256((salt + password).encode()).hexdigest()
with open('$PASSWORD_FILE', 'w') as f:
    f.write(salt + ':' + h + '\n')
"
        echo ""
        echo "[SUCCESS] Admin password set"
        echo ""
        echo "    Your password is: $admin_password"
        echo ""
        echo "    Save this password! You will need it to access settings at"
        echo "    http://scoreboard.local:5001/settings"
        echo ""
        ;;
    2)
        echo ""
        read -s -p "Enter admin password: " admin_password
        echo ""
        read -s -p "Confirm password: " admin_password_confirm
        echo ""
        if [ "$admin_password" != "$admin_password_confirm" ]; then
            echo "[ERROR] Passwords do not match. Skipping password setup."
        elif [ -z "$admin_password" ]; then
            echo "[ERROR] Password cannot be empty. Skipping password setup."
        else
            python3 -c "
import hashlib, secrets
password = '$admin_password'
salt = secrets.token_hex(16)
h = hashlib.sha256((salt + password).encode()).hexdigest()
with open('$PASSWORD_FILE', 'w') as f:
    f.write(salt + ':' + h + '\n')
"
            echo "[SUCCESS] Admin password set"
        fi
        ;;
    3)
        echo "[SUCCESS] Skipping password setup (open access)"
        # Remove password file if it exists to disable auth
        rm -f "$PASSWORD_FILE"
        ;;
    *)
        echo "Invalid choice, skipping password setup"
        ;;
esac

echo ""
echo " Configuration complete!"
echo ""
echo "Your settings have been applied to:"
echo "- src/static/js/config.js (theme, timezone, favorite team, screensaver)"
echo "- src/eink_config.json (refresh interval and screensaver)"
echo ""
echo "Next steps:"
echo "1. Test display: python src/eink_display.py --once"
echo "2. Start services: sudo systemctl start sports-server.service sports-display.service"
echo "3. Access settings at: http://scoreboard.local:5001/settings"
