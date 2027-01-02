"""Serialize settings editors and recover an interrupted two-file update."""

import fcntl
import json
import os
import stat
from contextlib import contextmanager
from pathlib import Path
from tempfile import NamedTemporaryFile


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
def settings_transaction(backend, frontend):
    """Hold a stable directory lock across reads, edits and publication.

    The previous contents remain available until both renames are durable.
    A reader after an interruption restores the last committed pair first.
    """
    backend, frontend = Path(backend), Path(frontend)
    journal = backend.with_name(f".{backend.name}.pending")

    def recover():
        if journal.exists():
            before = json.loads(journal.read_text())
            for path, key in [(backend, "backend"), (frontend, "frontend")]:
                if path.read_text() != before[key]:
                    _replace(path, before[key])
            journal.unlink()
            _sync_directory(journal.parent)

    def publish(*, eink=None, js=None):
        paired = eink is not None and js is not None
        if paired:
            _replace(
                journal,
                {"backend": backend.read_text(), "frontend": frontend.read_text()},
            )
        try:
            if eink is not None:
                _replace(backend, eink)
            if js is not None:
                _replace(frontend, js)
            if paired:
                journal.unlink()
                _sync_directory(journal.parent)
        except Exception:
            recover()
            raise

    # Locking the file itself would leave a waiter holding the old inode
    # as soon as the first writer replaces it.
    fd = os.open(backend.parent, os.O_RDONLY)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        recover()
        yield publish
    finally:
        os.close(fd)
