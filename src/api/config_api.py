"""
Configuration API endpoints for reading and writing scoreboard settings.

Provides GET/POST /api/config for the web settings panel.
Supports the original settings pair and an imported, self-contained JSON file.
"""

import json
import logging
import os
import re
import time
from collections import OrderedDict
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from flask import Blueprint, Response, jsonify, request

from api.auth import login_required, validate_csrf_token
from config.settings_store import JS_PATH, runtime_path, settings_transaction

logger = logging.getLogger(__name__)

config_bp = Blueprint("config", __name__)

EINK_CONFIG_PATH = str(runtime_path())
JS_CONFIG_PATH = str(JS_PATH)

# Maps between JS constant references and actual values
TIMEZONE_MAP = {
    "America/New_York": "TIMEZONES.EASTERN",
    "America/Chicago": "TIMEZONES.CENTRAL",
    "America/Denver": "TIMEZONES.MOUNTAIN",
    "America/Los_Angeles": "TIMEZONES.PACIFIC",
    "America/Phoenix": "TIMEZONES.ARIZONA",
    "America/Anchorage": "TIMEZONES.ALASKA",
    "Pacific/Honolulu": "TIMEZONES.HAWAII",
}

TIMEZONE_REVERSE = {v: k for k, v in TIMEZONE_MAP.items()}

THEME_MAP = {
    "default": "THEMES.DEFAULT",
    "team_colors": "THEMES.TEAM_COLORS",
    "mlb_scoreboard": "THEMES.MLB_SCOREBOARD",
}

THEME_REVERSE = {v: k for k, v in THEME_MAP.items()}

SCREENSAVER_MODE_MAP = {
    "off": "SCREENSAVER_MODES.OFF",
    "no_games": "SCREENSAVER_MODES.NO_GAMES",
    "after_last_game": "SCREENSAVER_MODES.AFTER_LAST_GAME",
}

SCREENSAVER_MODE_REVERSE = {v: k for k, v in SCREENSAVER_MODE_MAP.items()}

SCREENSAVER_FEED_TYPES = ["news", "photos", "both"]

# The display, settings page and numbered setup menu use the same names.
TEAM_NAMES = json.loads(
    (
        Path(__file__).resolve().parents[1] / "static/js/constants/mlb-teams.json"
    ).read_text()
)
MLB_TEAMS = sorted(TEAM_NAMES)

BACKEND_FIELDS = {"refresh_interval", "screensaver_mode", "screensaver_feed_type"}
FRONTEND_FIELDS = {
    "favorite_teams",
    "timezone",
    "theme",
    "show_screensaver",
    "eink_optimized_contrast",
    "show_standings",
    "screensaver_mode",
}
DISPLAY_KEY = "scoreboard_display"
DISPLAY_FIELDS = FRONTEND_FIELDS - {"screensaver_mode", "show_screensaver"}


def display_preferences(document):
    """Return the imported preferences, or None for the original file pair."""
    if not isinstance(document, dict):
        raise ValueError("Expected a scoreboard settings object")
    if DISPLAY_KEY not in document:
        return None
    stored = document[DISPLAY_KEY]
    if (
        not isinstance(stored, dict)
        or stored.keys() != DISPLAY_FIELDS | {"version"}
        or type(stored["version"]) is not int
        or stored["version"] != 1
    ):
        raise ValueError("Incomplete or unsupported display settings")
    # The scheduler owns the mode. A second flag could disagree with it.
    mode = document.get("screensaver_mode")
    values = {key: stored[key] for key in DISPLAY_FIELDS}
    values.update(screensaver_mode=mode, show_screensaver=mode != "off")
    errors = validate_config(
        values | {key: document[key] for key in BACKEND_FIELDS & document.keys()}
    )
    if errors:
        raise ValueError("Invalid stored scoreboard settings")
    return values


def settings_document(backend, frontend):
    """Combine validated fields without retaining a second copy of the mode."""
    stored = {"version": 1, **{key: frontend[key] for key in sorted(DISPLAY_FIELDS)}}
    document = backend | {DISPLAY_KEY: stored}
    display_preferences(document)
    return document


def parse_favorites(content):
    teams = re.search(r"favoriteTeams\s*=\s*\{([^}]+)\}", content)
    if not teams:
        return {}
    return {
        league: re.findall(r"""['"]([^'"]+)['"]""", values)
        for league, values in re.findall(r"(\w+):\s*(\[[^\]]*\]|null)", teams[1])
    }


def read_eink_config():
    """Read the active JSON file. Call inside the transaction for paired reads."""
    return json.loads(Path(EINK_CONFIG_PATH).read_text())


def write_eink_config(config):
    """Write dict to eink_config.json."""
    with settings_transaction(EINK_CONFIG_PATH, JS_CONFIG_PATH) as publish:
        preferences = display_preferences(read_eink_config())
        if preferences is not None:
            config = settings_document(config, preferences)
        publish(eink=config)


def read_js_config():
    """Parse config.js and return user-configurable values as a dict.

    Resolves JS constant references (e.g., TIMEZONES.PACIFIC -> America/Los_Angeles).
    """
    path = os.path.normpath(JS_CONFIG_PATH)
    with open(path) as f:
        content = f.read()

    return _parse_js_config(content)


def _parse_js_config(content):
    config = {}

    # Parse FEATURE_FLAGS
    flags_match = re.search(r"export const FEATURE_FLAGS\s*=\s*\{([^}]+)\}", content)
    if flags_match:
        flags_block = flags_match.group(1)
        config["show_standings"] = "SHOW_STANDINGS: true" in flags_block
        config["eink_optimized_contrast"] = (
            "EINK_OPTIMIZED_CONTRAST: true" in flags_block
        )
        config["show_screensaver"] = "SHOW_SCREENSAVER: true" in flags_block

    config["favorite_teams"] = parse_favorites(content).get("mlb", [])

    # Parse displayTimezone
    tz_match = re.search(r"export const displayTimezone\s*=\s*(.+?);", content)
    if tz_match:
        tz_val = tz_match.group(1).strip()
        # Resolve TIMEZONES.X constant or strip quotes from direct string
        if tz_val in TIMEZONE_REVERSE:
            config["timezone"] = TIMEZONE_REVERSE[tz_val]
        else:
            config["timezone"] = tz_val.strip("'\"")

    # Parse currentTheme
    theme_match = re.search(r"export const currentTheme\s*=\s*(.+?);", content)
    if theme_match:
        theme_val = theme_match.group(1).strip()
        if theme_val in THEME_REVERSE:
            config["theme"] = THEME_REVERSE[theme_val]
        else:
            config["theme"] = theme_val.strip("'\"")

    # Parse screensaverMode
    mode_match = re.search(r"export const screensaverMode\s*=\s*(.+?);", content)
    if mode_match:
        mode_val = mode_match.group(1).strip()
        if mode_val in SCREENSAVER_MODE_REVERSE:
            config["screensaver_mode"] = SCREENSAVER_MODE_REVERSE[mode_val]
        else:
            config["screensaver_mode"] = mode_val.strip("'\"")

    return config


def write_js_config(updates):
    save_settings(updates)


def _render_js_config(updates):
    """Update specific values in config.js while preserving the rest of the file.

    Accepts resolved values (e.g., "America/Los_Angeles") and converts
    to JS constant references (e.g., TIMEZONES.PACIFIC) when possible.
    """
    path = os.path.normpath(JS_CONFIG_PATH)
    with open(path) as f:
        content = f.read()

    if "favorite_teams" in updates:
        teams = updates["favorite_teams"]
        if teams:
            teams_js = ", ".join(f"'{t}'" for t in teams)
            teams_val = f"[{teams_js}]"
        else:
            teams_val = "null"
        content = re.sub(
            r"(export const favoriteTeams\s*=\s*\{[^}]*?\bmlb:\s*)(?:\[[^\]]*\]|null)",
            rf"\g<1>{teams_val}",
            content,
        )

    if "timezone" in updates:
        tz = updates["timezone"]
        tz_js = TIMEZONE_MAP.get(tz, f"'{tz}'")
        content = re.sub(
            r"(export const displayTimezone\s*=\s*).+?;",
            rf"\g<1>{tz_js};",
            content,
        )

    if "theme" in updates:
        theme = updates["theme"]
        theme_js = THEME_MAP.get(theme, f"'{theme}'")
        content = re.sub(
            r"(export const currentTheme\s*=\s*).+?;",
            rf"\g<1>{theme_js};",
            content,
        )

    if "screensaver_mode" in updates:
        mode = updates["screensaver_mode"]
        mode_js = (
            SCREENSAVER_MODE_MAP[mode]
            if "export const SCREENSAVER_MODES" in content
            else f"'{mode}'"
        )
        content = re.sub(
            r"(export const screensaverMode\s*=\s*).+?;",
            rf"\g<1>{mode_js};",
            content,
        )
        if "export const screensaverMode" not in content:
            content += f"\nexport const screensaverMode = '{mode}';\n"
        # Derive SHOW_SCREENSAVER from screensaver_mode
        updates = {**updates, "show_screensaver": mode != "off"}

    # Build FEATURE_FLAGS from individual boolean fields
    flag_keys = {
        "show_standings": "SHOW_STANDINGS",
        "eink_optimized_contrast": "EINK_OPTIMIZED_CONTRAST",
        "show_screensaver": "SHOW_SCREENSAVER",
    }
    flag_updates = {
        js_key: updates[py_key]
        for py_key, js_key in flag_keys.items()
        if py_key in updates
    }
    if flag_updates:
        # Read current flags first so we only update what was sent
        current = read_js_config()
        flags = {
            "SHOW_STANDINGS": updates.get(
                "show_standings", current.get("show_standings", False)
            ),
            "EINK_OPTIMIZED_CONTRAST": updates.get(
                "eink_optimized_contrast",
                current.get("eink_optimized_contrast", True),
            ),
            "SHOW_SCREENSAVER": updates.get(
                "show_screensaver", current.get("show_screensaver", True)
            ),
        }
        flags_str = ", ".join(
            f"{k}: {'true' if v else 'false'}" for k, v in flags.items()
        )
        content = re.sub(
            r"(export const FEATURE_FLAGS\s*=\s*)\{[^}]+\}",
            rf"\g<1>{{ {flags_str} }}",
            content,
        )

    parsed = _parse_js_config(content)
    if any(parsed.get(key) != value for key, value in updates.items()):
        raise ValueError("Could not persist all requested display settings")
    return content


# Flask serves the Pi in one process. Keep a bounded record of open forms
# so page-exit saves and earlier in-flight requests cannot land in reverse.
_last_edits = OrderedDict()


def save_settings(data, edit=None):
    """Apply a validated partial edit to the latest committed settings."""
    with settings_transaction(EINK_CONFIG_PATH, JS_CONFIG_PATH) as publish:
        if edit:
            page, revision = edit
            seen = _last_edits.get(page, {})
            data = {
                key: value for key, value in data.items() if revision > seen.get(key, 0)
            }
            if not data:
                return []
        updated = list(data)
        eink = read_eink_config()
        preferences = display_preferences(eink)
        if "show_screensaver" in data and "screensaver_mode" not in data:
            mode = (preferences or read_js_config()).get(
                "screensaver_mode", eink.get("screensaver_mode", "no_games")
            )
            if not data["show_screensaver"]:
                mode = "off"
            elif mode == "off":
                mode = "no_games"
            data = {**data, "screensaver_mode": mode}
        backend = {key: data[key] for key in data.keys() & BACKEND_FIELDS}
        if "refresh_interval" in backend:
            backend["refresh_interval"] = int(backend["refresh_interval"])
        frontend = {key: data[key] for key in data.keys() & FRONTEND_FIELDS}
        if preferences is None:
            publish(
                eink=eink | backend if backend else None,
                js=_render_js_config(frontend) if frontend else None,
            )
        else:
            document = settings_document(eink | backend, preferences | frontend)
            # Reject incompatible templates before persisting any edit.
            _render_js_config(display_preferences(document))
            publish(eink=document)
        if edit:
            # Both API names edit the same choice, including on legacy clients.
            changed = set(data)
            if "screensaver_mode" in changed:
                changed.add("show_screensaver")
            _last_edits[page] = seen | dict.fromkeys(changed, revision)
            _last_edits.move_to_end(page)
            if len(_last_edits) > 128:
                _last_edits.popitem(last=False)
        return updated


def current_settings():
    with settings_transaction(EINK_CONFIG_PATH, JS_CONFIG_PATH):
        eink = read_eink_config()
        js = display_preferences(eink) or read_js_config()
    return {
        "refresh_interval": eink.get("refresh_interval", 360),
        "favorite_teams": js.get("favorite_teams", []),
        "timezone": js.get("timezone", "America/New_York"),
        "theme": js.get("theme", "default"),
        "show_screensaver": js.get("show_screensaver", True),
        "eink_optimized_contrast": js.get("eink_optimized_contrast", True),
        "show_standings": js.get("show_standings", False),
        "screensaver_mode": js.get(
            "screensaver_mode",
            eink.get("screensaver_mode", "no_games"),
        ),
        "screensaver_feed_type": eink.get("screensaver_feed_type", "news"),
        "available_teams": MLB_TEAMS,
        "available_timezones": list(TIMEZONE_MAP.keys()),
        "available_themes": list(THEME_MAP.keys()),
        "available_screensaver_modes": list(SCREENSAVER_MODE_MAP.keys()),
        "available_screensaver_feed_types": SCREENSAVER_FEED_TYPES,
    }


def display_module():
    """Serve the existing ES module contract to browsers and the screensaver."""
    with settings_transaction(EINK_CONFIG_PATH, JS_CONFIG_PATH):
        preferences = display_preferences(read_eink_config())
        if preferences is not None:
            return _render_js_config(preferences)
        with open(JS_CONFIG_PATH) as source:
            return source.read()


@config_bp.get("/static/js/config.js")
def get_display_module():
    try:
        source = display_module()
    except (OSError, ValueError):
        logger.exception("Display settings unavailable")
        return Response(status=503, headers={"Cache-Control": "no-store"})
    return Response(
        source, mimetype="text/javascript", headers={"Cache-Control": "no-store"}
    )


@config_bp.route("/api/config", methods=["GET"])
def get_config():
    """Return the effective settings and supported options."""
    try:
        return jsonify(current_settings())
    except Exception as e:
        logger.error(f"Error reading config: {e}")
        return jsonify({"error": str(e)}), 500


@config_bp.route("/api/config", methods=["POST"])
@login_required
def update_config():
    """Update configuration. Accepts partial updates."""
    try:
        if not validate_csrf_token():
            return jsonify({"error": "Invalid CSRF token"}), 403

        data = request.get_json(silent=True)
        if not data:
            return jsonify({"error": "No JSON data provided"}), 400

        # Validate inputs
        errors = validate_config(data)
        if errors:
            return jsonify({"error": "Validation failed", "details": errors}), 400

        edit = None
        if "X-Settings-Edit" in request.headers:
            match = re.fullmatch(
                r"([a-f0-9]{32})/([1-9][0-9]{0,9})", request.headers["X-Settings-Edit"]
            )
            if not match:
                return jsonify(error="Invalid edit number"), 400
            edit = (match[1], int(match[2]))
        updated = save_settings(data, edit)

        logger.info("Configuration updated: %s", updated)

        # Reload settings held by the running scheduler
        service_restarted = False
        if set(updated) & {"refresh_interval", "screensaver_mode", "show_screensaver"}:
            service_restarted = _restart_display_service()

        return jsonify(
            {
                "status": "ok",
                "updated": updated,
                "service_restarted": service_restarted,
            }
        )

    except Exception as e:
        logger.error(f"Error updating config: {e}")
        return jsonify({"error": str(e)}), 500


@config_bp.route("/api/config/status", methods=["GET"])
def get_status():
    """Return service status and system information."""
    try:
        status = {
            "server_uptime": _get_server_uptime(),
            "screenshot_age": _get_screenshot_age(),
        }

        # Add systemd service status if available
        services = _get_service_status()
        if services:
            status["services"] = services

        return jsonify(status)

    except Exception as e:
        logger.error(f"Error getting status: {e}")
        return jsonify({"error": str(e)}), 500


def validate_config(data):
    """Validate configuration values. Returns list of error strings."""
    if not isinstance(data, dict):
        return ["Expected a settings object"]
    errors = [
        f"Unknown setting: {key}"
        for key in data.keys() - BACKEND_FIELDS - FRONTEND_FIELDS
    ]

    if "refresh_interval" in data:
        try:
            raw = data["refresh_interval"]
            if isinstance(raw, bool) or (
                isinstance(raw, float) and not raw.is_integer()
            ):
                raise ValueError
            interval = int(raw)
            if interval < 60 or interval > 3600:
                errors.append("refresh_interval must be between 60 and 3600 seconds")
        except (ValueError, TypeError):
            errors.append("refresh_interval must be a number of whole seconds")

    if "favorite_teams" in data:
        teams = data["favorite_teams"]
        if not isinstance(teams, list):
            errors.append("favorite_teams must be a list")
        elif teams:
            invalid = [t for t in teams if t not in MLB_TEAMS]
            if invalid:
                errors.append(f"Invalid team names: {invalid}")

    if "timezone" in data:
        tz = data["timezone"]
        try:
            if not isinstance(tz, str):
                raise ValueError
            ZoneInfo(tz)
        except (ZoneInfoNotFoundError, ValueError):
            errors.append(f"Invalid timezone: {tz}")

    if "theme" in data:
        theme = data["theme"]
        if not isinstance(theme, str) or theme not in THEME_MAP:
            errors.append(
                f"Invalid theme: {theme}. Must be one of: {list(THEME_MAP.keys())}"
            )

    for bool_field in ["show_screensaver", "eink_optimized_contrast", "show_standings"]:
        if bool_field in data and not isinstance(data[bool_field], bool):
            errors.append(f"{bool_field} must be a boolean")

    if "screensaver_mode" in data:
        mode = data["screensaver_mode"]
        if not isinstance(mode, str) or mode not in SCREENSAVER_MODE_MAP:
            errors.append(
                f"Invalid screensaver_mode: {mode}. "
                f"Must be one of: {list(SCREENSAVER_MODE_MAP.keys())}"
            )

        elif "show_screensaver" in data and data["show_screensaver"] != (mode != "off"):
            errors.append("show_screensaver conflicts with screensaver_mode")

    if "screensaver_feed_type" in data:
        feed_type = data["screensaver_feed_type"]
        if feed_type not in SCREENSAVER_FEED_TYPES:
            errors.append(
                f"Invalid screensaver_feed_type: {feed_type}. "
                f"Must be one of: {SCREENSAVER_FEED_TYPES}"
            )

    return errors


# Server start time for uptime calculation
_server_start_time = time.time()


def _get_server_uptime():
    """Return server uptime in seconds."""
    return int(time.time() - _server_start_time)


def _get_screenshot_age():
    """Return age of the latest screenshot in seconds, or None."""
    try:
        screenshot_path = os.path.expanduser(
            os.environ.get(
                "EINK_SCREENSHOT_PATH",
                read_eink_config().get("screenshot_path", "/tmp/sports_display.png"),
            )
        )
        if os.path.exists(screenshot_path):
            return int(time.time() - os.path.getmtime(screenshot_path))
    except (OSError, ValueError):
        pass
    return None


def _get_service_status():
    """Return status of systemd services, or None if not available."""
    try:
        import subprocess

        services = {}
        for svc in ["sports-server", "sports-display", "sports-watchdog"]:
            result = subprocess.run(
                ["/usr/bin/systemctl", "is-active", f"{svc}.service"],
                capture_output=True,
                text=True,
                timeout=5,
            )
            services[svc] = result.stdout.strip()
        return services
    except (FileNotFoundError, subprocess.TimeoutExpired):
        return None


def _restart_display_service():
    """Restart sports-display service to pick up config changes."""
    try:
        import subprocess

        result = subprocess.run(
            [
                "/usr/bin/sudo",
                "/usr/bin/systemctl",
                "restart",
                "sports-display.service",
            ],
            capture_output=True,
            text=True,
            timeout=30,
        )
        if result.returncode == 0:
            logger.info("Display service restarted after config change")
            return True
        else:
            logger.error(f"Failed to restart display service: {result.stderr.strip()}")
            return False
    except Exception as e:
        logger.error(f"Error restarting display service: {e}")
        return False


# Allowed services for restart (whitelist for safety)
_ALLOWED_SERVICES = {"sports-display", "sports-watchdog"}


@config_bp.route("/api/services/status", methods=["GET"])
def get_services_status():
    """Return detailed status of all three systemd services."""
    try:
        import subprocess

        services = {}
        for svc in ["sports-server", "sports-display", "sports-watchdog"]:
            svc_name = f"{svc}.service"
            info = {"status": "unknown"}

            try:
                # Get active state
                result = subprocess.run(
                    ["/usr/bin/systemctl", "is-active", svc_name],
                    capture_output=True,
                    text=True,
                    timeout=5,
                )
                info["status"] = result.stdout.strip()

                # Get uptime from ActiveEnterTimestamp
                result = subprocess.run(
                    [
                        "/usr/bin/systemctl",
                        "show",
                        svc_name,
                        "--property=ActiveEnterTimestamp",
                    ],
                    capture_output=True,
                    text=True,
                    timeout=5,
                )
                timestamp_line = result.stdout.strip()
                if "=" in timestamp_line:
                    info["started_at"] = timestamp_line.split("=", 1)[1].strip()

            except subprocess.TimeoutExpired:
                info["status"] = "timeout"

            services[svc] = info

        # System uptime
        try:
            with open("/proc/uptime") as f:
                system_uptime = int(float(f.read().split()[0]))
        except (FileNotFoundError, ValueError):
            system_uptime = None

        return jsonify(
            {
                "services": services,
                "system_uptime": system_uptime,
                "server_uptime": _get_server_uptime(),
                "screenshot_age": _get_screenshot_age(),
            }
        )

    except FileNotFoundError:
        return jsonify({"error": "systemctl not available"}), 503
    except Exception as e:
        logger.error(f"Error getting service status: {e}")
        return jsonify({"error": str(e)}), 500


@config_bp.route("/api/services/restart", methods=["POST"])
@login_required
def restart_service():
    """Restart a scoreboard service. Requires sudoers rule on Pi."""
    try:
        import subprocess

        data = request.get_json(silent=True) or {}
        service = data.get("service", "sports-display")

        if service not in _ALLOWED_SERVICES:
            return (
                jsonify(
                    {
                        "error": f"Service '{service}' not allowed. "
                        f"Must be one of: {sorted(_ALLOWED_SERVICES)}"
                    }
                ),
                400,
            )

        svc_name = f"{service}.service"
        logger.info(f"Restarting service: {svc_name}")

        result = subprocess.run(
            ["/usr/bin/sudo", "/usr/bin/systemctl", "restart", svc_name],
            capture_output=True,
            text=True,
            timeout=30,
        )

        if result.returncode == 0:
            return jsonify({"status": "ok", "service": service, "action": "restarted"})
        else:
            error_msg = result.stderr.strip() or "Unknown error"
            logger.error(f"Failed to restart {svc_name}: {error_msg}")
            return jsonify({"error": error_msg, "service": service}), 500

    except subprocess.TimeoutExpired:
        return jsonify({"error": "Restart timed out"}), 504
    except FileNotFoundError:
        return jsonify({"error": "systemctl not available"}), 503
    except Exception as e:
        logger.error(f"Error restarting service: {e}")
        return jsonify({"error": str(e)}), 500
