"""Serialize settings editors and recover an interrupted two-file update."""

import fcntl
import json
import logging
import os
import stat
from contextlib import ExitStack, contextmanager
from pathlib import Path
from tempfile import NamedTemporaryFile
from uuid import UUID, uuid4

SRC = Path(__file__).resolve().parents[1]
JS_PATH = SRC / "static/js/config.js"


def runtime_path(override=None):
    return (
        Path(override or os.environ.get("EINK_CONFIG_PATH") or SRC / "eink_config.json")
        .expanduser()
        .resolve()
    )


def read_runtime_config(path=None):
    backend = runtime_path(path)
    with settings_transaction(backend, JS_PATH):
        return json.loads(backend.read_text())


def _sync_directory(directory):
    fd = os.open(directory, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _replace(path, value):
    """Write in the target directory so publication is a single rename."""
    mode = 0o600
    if path.exists():
        mode = stat.S_IMODE(path.stat().st_mode)
        if not mode & 0o222 or not os.access(path, os.W_OK):
            raise PermissionError(f"Read-only settings file: {path.name}")

    with NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as stream:
        staged = Path(stream.name)
        try:
            if isinstance(value, str):
                stream.write(value)
            else:
                json.dump(value, stream, indent=2)
                stream.write("\n")
            stream.flush()
            os.fchmod(stream.fileno(), mode)
            os.fsync(stream.fileno())
            stream.close()
            os.replace(staged, path)
            _sync_directory(path.parent)
        finally:
            staged.unlink(missing_ok=True)


@contextmanager
def settings_transaction(backend, frontend, *, related=()):
    """Hold a stable directory lock across reads, edits and publication.

    The previous contents remain available until both renames are durable.
    A reader after an interruption restores the last committed pair first.
    """
    backend, frontend = Path(backend).absolute(), Path(frontend).absolute()
    # An offline restore reads a third file under the same ordered locks.
    backends = {backend, *(Path(path).absolute() for path in related)}
    if frontend == JS_PATH:
        # An upgrade always edits the tracked pair, while a running server
        # may use an external JSON file. Recover both before reading config.js.
        backends.update((SRC / "eink_config.json", runtime_path()))

    # Lock stable directories in the same order even across file replacements.
    with ExitStack() as locks:
        for directory in sorted({p.parent.resolve() for p in backends | {frontend}}):
            fd = os.open(directory, os.O_RDONLY)
            locks.callback(os.close, fd)
            fcntl.flock(fd, fcntl.LOCK_EX)
        for other in backends - {backend}:
            _recover_pair(other, frontend)
        yield _recover_pair(backend, frontend)


def _recover_pair(backend, frontend):
    """Recover a locked pair and return its publisher."""
    journal = backend.with_name(f".{backend.name}.scoreboard-pending")

    committed = journal.with_suffix(".scoreboard-committed")
    paths = (backend, frontend)

    def backup_paths(key):
        return {
            path: path.with_name(f".{path.name}.{key.hex}.previous") for path in paths
        }

    def discard_backups(backups):
        for copy in backups.values():
            copy.unlink(missing_ok=True)

    def rollback(backups):
        # Restoring an old inode needs no new temporary file, even on ENOSPC.
        for path, copy in backups.items():
            if copy.exists() and (not path.exists() or not copy.samefile(path)):
                os.replace(copy, path)
        # Attempt both restores before syncing. A failed sync leaves the
        # journal in place so the next reader completes the recovery.
        for directory in {path.parent for path in paths}:
            _sync_directory(directory)
        journal.unlink(missing_ok=True)
        _sync_directory(journal.parent)
        discard_backups(backups)

    def publish(*, eink=None, js=None, before_replace=None):
        changes = {
            path: value
            for path, value in zip(paths, (eink, js), strict=True)
            if value is not None
        }
        if not changes:
            return
        key = uuid4()
        backups = backup_paths(key)
        _replace(journal, key.hex)
        try:
            for path in changes:
                os.link(path, backups[path])
                _sync_directory(path.parent)
            if before_replace is not None:
                before_replace()
            for path, value in changes.items():
                _replace(path, value)
            # Keep the transaction ID through the directory sync. If the
            # sync fails, put the marker back before touching either file.
            os.replace(journal, committed)
            _sync_directory(journal.parent)
        except Exception:
            if committed.exists():
                os.replace(committed, journal)
            rollback(backups)
            raise

        # Retain the commit marker if cleanup needs another attempt.
        try:
            discard_backups(backups)
            committed.unlink()
        except OSError:
            logging.exception("Could not remove old settings backups")

    if journal.exists():
        rollback(backup_paths(UUID(journal.read_text())))
    if committed.exists():
        discard_backups(backup_paths(UUID(committed.read_text())))
        committed.unlink()
    return publish
