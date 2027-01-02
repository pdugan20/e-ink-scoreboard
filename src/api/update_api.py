"""
Software update API endpoints for checking and applying updates.

Provides GET /api/update/status to check for available updates
and POST /api/update/apply to run the upgrade script.
"""

import logging
import os
import re
import subprocess
from datetime import datetime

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
            update_available=int(count) > 0,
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


@update_bp.route("/api/update/apply", methods=["POST"])
@login_required
def apply_update():
    """Run the upgrade script to pull latest code and restart services."""
    try:
        if not validate_csrf_token():
            return jsonify({"error": "Invalid CSRF token"}), 403

        if not os.path.isfile(UPGRADE_SCRIPT):
            return jsonify({"error": "Upgrade script not found"}), 404

        # Capture current commit before upgrade
        head_before = _git("rev-parse", "--short", "HEAD")
        old_version = head_before.stdout.strip() if head_before.returncode == 0 else ""

        logger.info("Starting software update from %s", old_version)

        # Run upgrade script with extended timeout (deps + playwright can be slow)
        # Ensure standard PATH is available (systemd services have minimal PATH)
        env = os.environ.copy()
        env["PATH"] = (
            "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin:"
            + env.get("PATH", "")
        )
        result = subprocess.run(
            ["/bin/bash", UPGRADE_SCRIPT],
            capture_output=True,
            text=True,
            timeout=300,
            cwd=PROJECT_DIR,
            env=env,
        )

        # Capture new commit after upgrade
        head_after = _git("rev-parse", "--short", "HEAD")
        new_version = head_after.stdout.strip() if head_after.returncode == 0 else ""

        if result.returncode == 0:
            logger.info("Software update complete: %s -> %s", old_version, new_version)
            return jsonify(
                {
                    "status": "ok",
                    "output": result.stdout,
                    "old_version": old_version,
                    "new_version": new_version,
                }
            )
        else:
            logger.error("Upgrade script failed: %s", result.stderr)
            return (
                jsonify(
                    {
                        "status": "error",
                        "output": result.stdout,
                        "error": result.stderr or "Upgrade script failed",
                    }
                ),
                500,
            )

    except subprocess.TimeoutExpired:
        return jsonify({"error": "Upgrade timed out (5 min limit)"}), 504
    except Exception as e:
        logger.error("Error applying update: %s", e)
        return jsonify({"error": str(e)}), 500
