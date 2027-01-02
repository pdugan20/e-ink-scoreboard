"""Fast-forward an installation without stashing or losing local preferences."""

import json
import subprocess
import sys
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from config.check_frontend import check_frontend
from config.settings_store import settings_transaction

PENDING = "refs/scoreboard/upgrade-base"
BACKEND = Path("src/eink_config.json")
FRONTEND = Path("src/static/js/config.js")


def git(*args):
    return subprocess.run(["git", *args], stdout=subprocess.PIPE, check=True).stdout


def merge_setting(path, base_commit, target, changed):
    """Merge into a private buffer. A conflict must never reach the display."""
    original = git("show", f"{base_commit}:{path}")
    incoming = git("show", f"{target}:{path}")
    current = path.read_bytes()
    if original == incoming:
        return current
    changed.append(path)
    if original == current:
        return incoming

    with TemporaryDirectory() as work:
        base = Path(work) / "base"
        new = Path(work) / "incoming"
        base.write_bytes(original)
        new.write_bytes(incoming)
        try:
            return git("merge-file", "--stdout", path, base, new)
        except subprocess.CalledProcessError as error:
            raise ValueError(
                f"Cannot merge local changes to {path}. Upgrade stopped."
            ) from error


def upgrade_checkout(target):
    with settings_transaction(BACKEND, FRONTEND) as publish:
        git("merge-base", "--is-ancestor", "HEAD", target)
        # Never turn a staged preference into an unstaged change.
        git("diff", "--cached", "--quiet")
        # If Git advanced before an interrupted publish, recovery restored
        # the old pair. Replay the incoming delta from its original base.
        previous = git("for-each-ref", "--format=%(objectname)", PENDING).strip()
        base = (previous or git("rev-parse", "HEAD").strip()).decode()
        changed = []
        backend = merge_setting(BACKEND, base, target, changed)
        frontend = merge_setting(FRONTEND, base, target, changed)
        json.loads(backend)
        # Validate imports from the incoming version, before changing HEAD.
        assets = git("archive", "--format=zip", target, "src/static/js", "src/config")
        with TemporaryDirectory() as root, ZipFile(BytesIO(assets)) as archive:
            archive.extractall(root)
            check_frontend(frontend.decode(), root=root)

        def fast_forward():
            if changed:
                git("update-ref", PENDING, base)
                git("restore", "--worktree", "--source=HEAD", "--", *changed)
            git("merge", "--ff-only", "--no-autostash", target)

        if changed:
            # Journal every setting Git touches before restoring the index
            # version. A rejected merge restores the user's original files.
            publish(
                eink=backend.decode() if BACKEND in changed else None,
                js=frontend.decode() if FRONTEND in changed else None,
                before_replace=fast_forward,
            )
        else:
            fast_forward()
        if previous or changed:
            git("update-ref", "-d", PENDING, base)


if __name__ == "__main__":
    try:
        upgrade_checkout(sys.argv[1])
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        sys.exit(f"Cannot update checkout: {error}")
