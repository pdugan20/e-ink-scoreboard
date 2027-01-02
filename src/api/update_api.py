"""
Software update API endpoints for checking and applying updates.

Provides GET /api/update/status to check for available updates
and POST /api/update/apply to run the upgrade script.
"""

import logging
import os
import re
import signal
import subprocess
from contextlib import suppress
from datetime import datetime
from threading import Lock

from flask import Blueprint, jsonify, request

from api.auth import login_required, validate_csrf_token

logger = logging.getLogger(__name__)

update_bp = Blueprint("update", __name__)

PROJECT_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
UPGRADE_SCRIPT = os.path.join(PROJECT_DIR, "scripts", "upgrade.sh")


def _git(*args, timeout=30):
    """Run a git command in the project directory and return stdout."""
    result = subprocess.run(
        ["/usr/bin/git", "-C", PROJECT_DIR] + list(args),
        capture_output=True,
        text=True,
        timeout=timeout,
    )
    return result


def _revision(ref):
    result = _git("rev-parse", "--verify", f"{ref}^{{commit}}")
    revision = result.stdout.strip()
    if result.returncode or not re.fullmatch(
        r"[0-9a-f]{40}(?:[0-9a-f]{24})?", revision
    ):
        raise ValueError(f"Unable to resolve {ref}")
    return revision


# Read once per server process. The checkout can change under a running server.
try:
    RUNNING_REVISION = _revision("HEAD")
except (OSError, ValueError, subprocess.TimeoutExpired):
    RUNNING_REVISION = None
_upgrade_lock = Lock()


def _commit_date(revision):
    result = _git("log", "-1", "--format=%ci", revision)
    if result.returncode:
        return ""
    try:
        stamp = datetime.strptime(result.stdout.strip()[:19], "%Y-%m-%d %H:%M:%S")
    except ValueError:
        return ""
    return stamp.strftime("%b %d, %Y")


@update_bp.route("/api/update/status", methods=["GET"])
def update_status():
    """Use a single pair of revisions, even if the update timer fetches again."""
    if RUNNING_REVISION is None:
        return jsonify(error="Could not identify the running server version"), 503
    try:
        if request.args.get("cached") != "true":
            fetch = _git("fetch", "origin", "main:refs/remotes/origin/main")
            if fetch.returncode:
                return jsonify(error="Could not fetch updates"), 503

        current = _revision("HEAD")
        latest = _revision("refs/remotes/origin/main")
        if current != latest:
            ancestor = _git("merge-base", "--is-ancestor", current, latest)
            if ancestor.returncode == 1:
                return jsonify(error="Local commits prevent an automatic update"), 409
            if ancestor.returncode:
                raise ValueError("Could not verify update history")
        behind = _git("rev-list", "--count", f"{current}..{latest}")
        count = behind.stdout.strip()
        if behind.returncode or not count.isdecimal():
            raise ValueError("Could not compare revisions")
        return jsonify(
            update_available=int(count) > 0 or RUNNING_REVISION != current,
            restart_pending=RUNNING_REVISION != current,
            running_revision=RUNNING_REVISION,
            current_commit=current[:7],
            latest_commit=latest[:7],
            current_revision=current,
            latest_revision=latest,
            current_date=_commit_date(current),
            commits_behind=int(count),
        )
    except subprocess.TimeoutExpired:
        return jsonify(error="Git command timed out"), 504
    except (OSError, ValueError) as error:
        logger.warning("Update status unavailable: %s", error)
        return jsonify(
            error="Could not verify the installed and available versions"
        ), 503


def _run_upgrade(command, env):
    # pip and Playwright may outlive a timed-out shell. Give this invocation
    # its own process group and reap it before another web update can start.
    process = subprocess.Popen(
        command,
        cwd=PROJECT_DIR,
        env=env,
        start_new_session=True,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        return subprocess.CompletedProcess(command, process.wait(timeout=300))
    except subprocess.TimeoutExpired:
        with suppress(ProcessLookupError):
            os.killpg(process.pid, signal.SIGKILL)
        process.wait()
        raise


@update_bp.route("/api/update/apply", methods=["POST"])
@login_required
def apply_update():
    """Prepare the requested version before asking systemd to stop this server."""
    if not validate_csrf_token():
        return jsonify(error="Invalid CSRF token"), 403
    if not os.path.isfile(UPGRADE_SCRIPT):
        return jsonify(error="Upgrade script not found"), 404
    if RUNNING_REVISION is None:
        return jsonify(error="Could not identify the running server version"), 503
    if not _upgrade_lock.acquire(blocking=False):
        return jsonify(error="An update is already running"), 409
    try:
        target = _revision("refs/remotes/origin/main")
        before = _revision("HEAD")
        data = request.get_json(silent=True) or {}
        if not isinstance(data, dict) or data.get("target_revision", target) != target:
            return jsonify(error="Available version changed. Check again."), 409
        if before == target == RUNNING_REVISION:
            return jsonify(error="This version is already running"), 409

        env = os.environ.copy()
        env["PATH"] = (
            "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin:"
            + env.get("PATH", "")
        )
        result = _run_upgrade(
            ["/bin/bash", UPGRADE_SCRIPT, "--web", target, RUNNING_REVISION], env=env
        )
        if result.returncode == 15:
            return jsonify(
                error="Run scripts/upgrade.sh on the Pi to install browser dependencies"
            ), 409
        if result.returncode == 14:
            return jsonify(error="Local code changes prevent an automatic update"), 409
        if result.returncode == 12:
            return jsonify(error="Available version changed. Check again."), 409
        if result.returncode == 13:
            return jsonify(
                error="Run scripts/upgrade.sh on the Pi to update services"
            ), 409
        if result.returncode or _revision("HEAD") != target:
            return jsonify(
                error="Could not install and verify the requested version"
            ), 500

        # systemd may stop the entire unit during this call. Only a subsequent
        # status response from the requested revision can confirm completion.
        restart = subprocess.run(
            ["/usr/bin/sudo", "/usr/bin/systemctl", "restart", "sports-server.service"],
            capture_output=True,
            timeout=60,
        )
        if restart.returncode:
            return jsonify(error="Could not restart the web server"), 500
        return jsonify(
            status="restarting",
            target_revision=target,
            old_version=before[:7],
            new_version=target[:7],
        ), 202
    except subprocess.TimeoutExpired:
        return jsonify(error="Update timed out"), 504
    except (OSError, ValueError) as error:
        logger.warning("Could not apply update: %s", error)
        return jsonify(error="Could not verify or run the upgrade"), 503
    finally:
        _upgrade_lock.release()
