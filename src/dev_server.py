#!/usr/bin/env python3
"""
E-Ink Scoreboard Flask application.
Run python src/dev_server.py for hot reload or add --production for Waitress.
"""

import glob
import logging
import os

import requests
from flask import Flask, jsonify, render_template, render_template_string, request
from flask_cors import CORS

# Import our modular API components
from api.auth import (
    auth_bp,
    auth_enabled,
    generate_csrf_token,
    is_authenticated,
    login_required,
)
from api.config_api import config_bp
from api.display_api import display_bp
from api.scores_api import fetch_mlb_schedule, fetch_nfl_games
from api.screensaver_api import get_screensaver_data_with_fallback
from api.static_files import setup_static_routes
from api.update_api import update_bp
from api.wifi_api import wifi_bp

app = Flask(__name__, template_folder="templates")
CORS(app)  # Enable CORS for development

# Secret key for sessions -- generated per install, stored in .flask_secret
_secret_file = os.path.join(os.path.dirname(__file__), ".flask_secret")
try:
    with open(_secret_file) as f:
        app.secret_key = f.read().strip()
except FileNotFoundError:
    import secrets

    app.secret_key = secrets.token_hex(32)
    with open(_secret_file, "w") as f:
        f.write(app.secret_key)

# Register API blueprints
app.register_blueprint(auth_bp)
app.register_blueprint(config_bp)
app.register_blueprint(display_bp)
app.register_blueprint(update_bp)
app.register_blueprint(wifi_bp)
setup_static_routes(app)

# Make auth helpers available in templates
app.jinja_env.globals["csrf_token"] = generate_csrf_token
app.jinja_env.globals["auth_enabled"] = auth_enabled
app.jinja_env.globals["is_authenticated"] = is_authenticated

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# Track file modification times for hot reload
file_timestamps = {}


def get_file_timestamp(filepath):
    try:
        return os.path.getmtime(filepath)
    except OSError:
        return 0


def get_files_to_watch():
    """Get all files to watch using glob patterns"""
    patterns = [
        "src/preview.html",
        "src/static/styles/*.css",
        "src/static/js/*.js",
        "src/static/js/constants/*.js",
    ]

    files = []
    for pattern in patterns:
        files.extend(glob.glob(pattern))

    return files


def check_files_changed():
    """Check if any watched files have changed"""
    files_to_watch = get_files_to_watch()
    changed = False

    for filepath in files_to_watch:
        if os.path.exists(filepath):
            current_time = get_file_timestamp(filepath)
            last_time = file_timestamps.get(filepath, 0)

            if current_time > last_time:
                file_timestamps[filepath] = current_time
                changed = True
                logger.info(f"File changed: {filepath}")

    return changed


@app.route("/")
def index():
    """Serve the preview HTML with hot reload script injected"""
    try:
        with open("src/preview.html") as f:
            html_content = f.read()

        # Inject hot reload script
        hot_reload_script = """
        <script>
        // Hot reload functionality
        let reloadIndicator = null;

        function showReloadIndicator(message, isError = false) {
            if (!reloadIndicator) {
                reloadIndicator = document.createElement('div');
                reloadIndicator.className = 'reload-indicator';
                document.body.appendChild(reloadIndicator);
            }
            reloadIndicator.textContent = message;
            reloadIndicator.className = 'reload-indicator show' + (isError ? ' error' : '');
            setTimeout(() => {
                if (reloadIndicator) reloadIndicator.classList.remove('show');
            }, 2000);
        }

        function checkForUpdates() {
            fetch('/check-updates')
                .then(response => response.json())
                .then(data => {
                    if (data.changed) {
                        showReloadIndicator('Reloading...', false);
                        setTimeout(() => location.reload(), 500);
                    }
                })
                .catch(err => {
                    console.log('Hot reload check failed:', err);
                });
        }

        // Check for updates every 1 second
        setInterval(checkForUpdates, 1000);

        // Show indicator on initial load
        document.addEventListener('DOMContentLoaded', () => {
            showReloadIndicator('Hot reload active', false);
        });
        </script>
        """

        # Insert before closing </body> tag
        html_content = html_content.replace("</body>", hot_reload_script + "</body>")

        return html_content
    except FileNotFoundError:
        return "src/preview.html not found", 404


@app.route("/settings")
@login_required
def settings():
    """Serve the settings page"""
    try:
        from api.config_api import current_settings

        return render_template("settings.html", config=current_settings())
    except Exception as e:
        logger.error(f"Error loading settings page: {e}")
        return f"Error loading settings: {e}", 500


@app.route("/display")
def display():
    """Serve clean display HTML for screenshots (no dev UI)"""
    try:
        from config.display_mode import display_mode

        with open(os.path.join(os.path.dirname(__file__), "display.html")) as f:
            return render_template_string(
                f.read(), mode=display_mode(request.query_string.decode("ascii"))
            )
    except FileNotFoundError:
        return "Display template not found", 404


@app.route("/check-updates")
def check_updates():
    """Endpoint to check if files have changed"""
    changed = check_files_changed()
    return jsonify({"changed": changed})


@app.route("/api/scores/<league>")
def get_scores(league):
    """Fetch live scores for the specified league"""
    try:
        if league == "MLB":
            from config.game_status import check_all_games_final

            games, complete = fetch_mlb_schedule()
            return jsonify(
                {
                    "games": games,
                    "all_games_final": complete and check_all_games_final(games),
                }
            )
        elif league == "NFL":
            games = fetch_nfl_games()
            return jsonify(
                {
                    "games": games,
                    "all_games_final": False,
                }
            )
        else:
            return jsonify({"error": "Invalid league"}), 400
    except requests.RequestException as e:
        logger.warning("Score source unavailable: %s", e)
        return jsonify(
            games=[], all_games_final=False, error="Scores temporarily unavailable"
        ), 503
    except Exception as e:
        logger.error(f"Error fetching scores: {e}")
        return jsonify({"error": str(e)}), 500


@app.route("/api/screensaver/<league>")
def get_screensaver(league):
    """Fetch screensaver article for favorite team in specified league.

    Supports ?feed_type=news|photos|both query param to override config.
    """
    try:
        from api.config_api import read_eink_config

        # Allow query param override for testing
        feed_type = request.args.get("feed_type")
        if not feed_type:
            eink_config = read_eink_config()
            feed_type = eink_config.get("screensaver_feed_type", "news")
        article_data = get_screensaver_data_with_fallback(league, feed_type)
        return jsonify(article_data)
    except Exception as e:
        logger.error(f"Error fetching screensaver data for {league}: {e}")
        return jsonify({"error": str(e)}), 500


def production_server(port, *, host="0.0.0.0"):
    """Keep the preview queue, settings ordering and update lock in one process."""
    from waitress import create_server

    return create_server(app, host=host, port=port, threads=4)


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="E-Ink Scoreboard Development Server")
    parser.add_argument(
        "--port", type=int, default=5001, help="Port to run the server on"
    )
    parser.add_argument(
        "--production",
        action="store_true",
        help="Run in production mode (debug=False, no hot-reload)",
    )
    args = parser.parse_args()

    if args.production:
        server = production_server(args.port)
        logger.info(
            "Serving scoreboard with Waitress on port %s", server.effective_port
        )
        server.run()
    else:
        # Development mode: debug + hot-reload
        # Initialize file timestamps
        for filepath in get_files_to_watch():
            if os.path.exists(filepath):
                file_timestamps[filepath] = get_file_timestamp(filepath)

        print("\nE-Ink Scoreboard Dev Server (Hot Reload)")
        print("=" * 50)
        print(f"Open in browser: http://localhost:{args.port}")
        print(f"Settings page:   http://localhost:{args.port}/settings")
        print("API endpoints:")
        print(f"  - http://localhost:{args.port}/api/scores/MLB")
        print(f"  - http://localhost:{args.port}/api/scores/NFL")
        print(f"  - http://localhost:{args.port}/api/screensaver/MLB")
        print(f"  - http://localhost:{args.port}/api/config")
        print("\nHot reload enabled:")
        print(
            "  - Edit src/preview.html, CSS in src/static/styles/, or JS in src/static/js/"
        )
        print("  - Browser will auto-refresh on save")
        print("=" * 50)
        print("\nPress Ctrl+C to stop\n")

        # Suppress werkzeug INFO logs for check-updates endpoint only
        import logging

        werkzeug_logger = logging.getLogger("werkzeug")

        class SuppressCheckUpdates(logging.Filter):
            def filter(self, record):
                return "GET /check-updates HTTP" not in record.getMessage()

        werkzeug_logger.addFilter(SuppressCheckUpdates())

        app.run(debug=True, port=args.port, use_reloader=False)
