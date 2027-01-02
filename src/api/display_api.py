"""
Display preview API endpoint.

Allows pushing a preview image to the e-ink display from the web settings panel.
Supports live scores, test data, and screensaver modes with auto-revert.
"""

import logging
import os
import subprocess
import sys
import threading
from urllib.parse import parse_qsl, urlencode, urlsplit

from flask import Blueprint, jsonify, request

from api import config_api
from api.auth import login_required, validate_csrf_token
from config.display_mode import VALID_MODES

logger = logging.getLogger(__name__)

display_bp = Blueprint("display", __name__)

# A single panel can only finish one preview or revert at a time.
_active_timer = None
_running = False
_queued = None
_timer_lock = threading.Lock()


@display_bp.route("/api/display/preview", methods=["POST"])
@login_required
def preview_display():
    """Push a preview image to the e-ink display with auto-revert."""
    try:
        if not validate_csrf_token():
            return jsonify({"error": "Invalid CSRF token"}), 403

        data = request.get_json(silent=True)
        if not data:
            return jsonify({"error": "No JSON data provided"}), 400

        mode = data.get("mode", "live")
        if mode not in VALID_MODES:
            return (
                jsonify(
                    {
                        "error": f"Invalid mode: {mode}. Must be one of: {sorted(VALID_MODES)}"
                    }
                ),
                400,
            )

        revert_delay = min(max(int(data.get("revert_in", 60)), 30), 300)

        config = config_api.read_eink_config()
        base = urlsplit(config.get("web_server_url", "http://localhost:5001/display"))
        query = [
            (key, value)
            for key, value in parse_qsl(base.query, keep_blank_values=True)
            if key not in VALID_MODES | {"mode"}
        ]
        live = base._replace(query=urlencode(query), fragment="").geturl()
        if mode != "live":
            query.append(("mode", mode))
        url = base._replace(query=urlencode(query), fragment="").geturl()

        # Run eink_display.py as subprocess (non-blocking)
        project_dir = os.path.normpath(
            os.path.join(os.path.dirname(__file__), "..", "..")
        )
        display_script = os.path.join(project_dir, "src", "eink_display.py")
        config_path = os.path.abspath(config_api.EINK_CONFIG_PATH)

        cmd = [
            sys.executable,
            display_script,
            "--once",
            "--force",
            "--config",
            config_path,
            "--url",
            url,
        ]

        logger.info(f"Starting display preview: mode={mode}, revert_in={revert_delay}s")
        with _timer_lock:
            _launch(cmd, project_dir, (revert_delay, [*cmd[:-1], live]))

        return jsonify({"status": "ok", "mode": mode, "revert_in": revert_delay})

    except Exception as e:
        logger.error(f"Error starting display preview: {e}")
        return jsonify({"error": str(e)}), 500


def _launch(cmd, project_dir, revert=None):
    """Called under _timer_lock. Keep only the newest waiting preview."""
    global _active_timer, _running, _queued
    if _running:
        _queued = (cmd, project_dir, revert)
        return

    process = subprocess.Popen(
        cmd,
        cwd=project_dir,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    _running = True
    if _active_timer is not None:
        _active_timer.cancel()
        _active_timer = None

    def finish():
        global _running, _queued
        if process.wait() != 0:
            logger.warning("Display preview process failed")
        with _timer_lock:
            _running = False
            if _queued:
                pending, _queued = _queued, None
                try:
                    _launch(*pending)
                    return
                except OSError as error:
                    logger.error("Could not launch queued preview: %s", error)
            if revert:
                delay, live = revert
                _schedule_revert(delay, project_dir, live)

    threading.Thread(target=finish, daemon=True).start()


def _schedule_revert(delay, project_dir, command):
    """Start the countdown after the preview finishes, under _timer_lock."""
    global _active_timer

    def revert():
        global _active_timer
        # cancel() cannot recall a callback that has already started.
        with _timer_lock:
            if _active_timer is not timer:
                return
            _active_timer = None
            try:
                _launch(command, project_dir)
            except OSError as error:
                logger.error("Error reverting display: %s", error)

    timer = threading.Timer(delay, revert)
    timer.daemon = True
    _active_timer = timer
    timer.start()
