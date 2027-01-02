"""Faults and concurrent edits at the settings boundary."""

import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Event
from unittest.mock import patch

import pytest

from api import config_api as config
from dev_server import app


@pytest.fixture
def files(tmp_path, monkeypatch):
    backend, frontend = tmp_path / "eink_config.json", tmp_path / "config.js"
    backend.write_bytes(Path(config.EINK_CONFIG_PATH).read_bytes())
    frontend.write_bytes(Path(config.JS_CONFIG_PATH).read_bytes())
    monkeypatch.setattr(config, "EINK_CONFIG_PATH", str(backend))
    monkeypatch.setattr(config, "JS_CONFIG_PATH", str(frontend))
    with patch.object(config, "_restart_display_service", return_value=True) as restart:
        yield backend, frontend, restart


def save(data):
    return app.test_client().post("/api/config", json=data)


def test_read_only_second_file_leaves_both_untouched(files):
    backend, frontend, restart = files
    before = backend.read_bytes(), frontend.read_bytes()
    frontend.chmod(0o444)
    assert save({"screensaver_mode": "off", "refresh_interval": 120}).status_code == 500
    assert (backend.read_bytes(), frontend.read_bytes()) == before
    restart.assert_not_called()


def test_short_write_does_not_destroy_config(files):
    backend, _, restart = files
    before = backend.read_bytes()

    def disk_full(config, stream, **kwargs):
        stream.write("{")
        raise OSError("disk full")

    with patch("api.config_api.json.dump", side_effect=disk_full):
        assert save({"refresh_interval": 120}).status_code == 500
    assert backend.read_bytes() == before
    restart.assert_not_called()
    assert save({"refresh_interval": 120}).status_code == 200


@pytest.mark.parametrize("interrupted", [False, True])
def test_second_publish_failure_rolls_back(files, monkeypatch, interrupted):
    backend, frontend, restart = files
    before = backend.read_bytes(), frontend.read_bytes()
    replace = os.replace

    def fail_frontend(source, target):
        if Path(target) == frontend:
            if interrupted:
                raise KeyboardInterrupt
            raise OSError("write unavailable")
        replace(source, target)

    monkeypatch.setattr(os, "replace", fail_frontend)
    if interrupted:
        with pytest.raises(KeyboardInterrupt):
            save({"screensaver_mode": "off"})
        # The next reader must recover before merging the two files.
        assert app.test_client().get("/api/config").status_code == 200
    else:
        assert save({"screensaver_mode": "off"}).status_code == 500
    assert (backend.read_bytes(), frontend.read_bytes()) == before
    restart.assert_not_called()
    assert set(backend.parent.iterdir()) == {backend, frontend}


@pytest.mark.parametrize(
    "first,second",
    [
        ({"refresh_interval": 120}, {"screensaver_feed_type": "photos"}),
        ({"show_standings": True}, {"eink_optimized_contrast": False}),
    ],
)
def test_overlapping_partial_saves_are_serialized(files, first, second):
    backend, frontend, _ = files
    reader = "read_eink_config" if "refresh_interval" in first else "read_js_config"
    original_read = getattr(config, reader)
    started, resume = Event(), Event()

    def pause_first_reader():
        current = original_read()
        if not started.is_set():
            started.set()
            assert resume.wait(3)
        return current

    with (
        patch.object(config, reader, side_effect=pause_first_reader),
        ThreadPoolExecutor(2) as pool,
    ):
        a = pool.submit(save, first)
        assert started.wait(3)
        b = pool.submit(save, second)
        try:
            b.result(timeout=0.2)
        except TimeoutError:
            pass
        finally:
            resume.set()
        assert a.result().status_code == b.result().status_code == 200

    data = app.test_client().get("/api/config").get_json()
    for key, expected in (first | second).items():
        assert data[key] == expected
    assert set(backend.parent.iterdir()) == {backend, frontend}


def test_rollback_does_not_need_free_space(files, monkeypatch):
    from config import settings_store

    backend, frontend, restart = files
    before = backend.read_bytes(), frontend.read_bytes()
    replace = os.replace

    def full(*args, **kwargs):
        raise OSError("disk full")

    def fail_second(source, target):
        if Path(target) == frontend:
            monkeypatch.setattr(settings_store, "NamedTemporaryFile", full)
            full()
        replace(source, target)

    monkeypatch.setattr(os, "replace", fail_second)
    assert save({"screensaver_mode": "off"}).status_code == 500
    assert (backend.read_bytes(), frontend.read_bytes()) == before
    assert app.test_client().get("/settings").status_code == 200
    restart.assert_not_called()


def test_sync_failure_rolls_back_single_file(files, monkeypatch):
    backend, _, restart = files
    before = backend.read_bytes()
    sync = os.fsync

    def fail_after_rename(fd):
        if backend.read_bytes() != before:
            raise OSError("sync failed")
        sync(fd)

    monkeypatch.setattr(os, "fsync", fail_after_rename)
    assert save({"refresh_interval": 120}).status_code == 500
    assert backend.read_bytes() == before
    restart.assert_not_called()


def test_ordinary_reads_leave_previous_user_backups_alone(files):
    backend, _, _ = files
    backup = backend.with_name(f".{backend.name}.previous")
    backup.write_text("user backup")
    assert app.test_client().get("/api/config").status_code == 200
    assert backup.read_text() == "user backup"


@pytest.mark.parametrize("interrupt_restore", [False, True])
def test_persistent_directory_sync_failure_after_publish_is_recoverable(
    files, interrupt_restore
):
    from config import settings_store

    backend, frontend, restart = files
    before = backend.read_bytes(), frontend.read_bytes()
    sync = settings_store._sync_directory
    replace = os.replace
    failed = False

    def reject_sync(directory):
        nonlocal failed
        if failed or (
            frontend.read_bytes() != before[1]
            and not list(backend.parent.glob("*.scoreboard-pending"))
        ):
            failed = True
            raise OSError("cannot sync")
        sync(directory)

    def replace_file(source, target):
        if failed and interrupt_restore and Path(target) == frontend:
            raise OSError("restore interrupted")
        replace(source, target)

    with (
        patch.object(settings_store, "_sync_directory", side_effect=reject_sync),
        patch("os.replace", side_effect=replace_file),
    ):
        assert save({"screensaver_mode": "off"}).status_code == 500
    assert failed
    restart.assert_not_called()
    assert app.test_client().get("/api/config").status_code == 200
    assert (backend.read_bytes(), frontend.read_bytes()) == before
    assert set(backend.parent.iterdir()) == {backend, frontend}


def test_recover_between_git_removing_and_replacing_a_settings_file(files):
    from config.settings_store import settings_transaction

    backend, frontend, _ = files
    before = frontend.read_bytes()

    def interrupt():
        frontend.unlink()
        raise InterruptedError

    with (
        pytest.raises(InterruptedError),
        settings_transaction(backend, frontend) as publish,
    ):
        publish(js="new", before_replace=interrupt)
    assert app.test_client().get("/api/config").status_code == 200
    assert frontend.read_bytes() == before


@pytest.fixture
def external_settings(files, monkeypatch):
    from config import settings_store as store

    tracked, frontend, _ = files
    external = tracked.parent / "runtime" / "preferences.json"
    external.parent.mkdir()
    external.write_bytes(tracked.read_bytes())
    monkeypatch.setattr(store, "SRC", tracked.parent)
    monkeypatch.setattr(store, "JS_PATH", frontend)
    monkeypatch.setenv("EINK_CONFIG_PATH", str(external))
    monkeypatch.setattr(config, "EINK_CONFIG_PATH", str(external))
    return tracked, frontend, external


def test_upgrade_cannot_overwrite_a_save_from_an_external_config(external_settings):
    from config.settings_store import settings_transaction

    backend, frontend, _ = external_settings
    saving = Event()

    def change_timezone():
        saving.set()
        return save({"timezone": "America/Phoenix"})

    with ThreadPoolExecutor(1) as pool:
        # The updater merges the tracked pair while Flask uses a different
        # backend location. Both still read and replace the same config.js.
        with settings_transaction(backend, frontend) as publish:
            merged = frontend.read_text() + "\n// new default\n"
            edit = pool.submit(change_timezone)
            assert saving.wait(3)
            try:
                edit.result(timeout=0.25)
            except TimeoutError:
                pass
            publish(js=merged)
        assert edit.result(timeout=3).status_code == 200

    assert "// new default" in frontend.read_text()
    assert config.read_js_config()["timezone"] == "America/Phoenix"


@pytest.mark.parametrize("interrupted_upgrade", [True, False])
def test_recover_shared_js_before_either_writer_accepts_edits(
    external_settings, monkeypatch, interrupted_upgrade
):
    from config import settings_store as store

    tracked, frontend, external = external_settings
    first, second = (tracked, external) if interrupted_upgrade else (external, tracked)
    original = frontend.read_bytes()

    def interrupt():
        frontend.unlink()
        frontend.write_bytes(original + b"\n// partial\n")
        raise KeyboardInterrupt

    with (
        pytest.raises(KeyboardInterrupt),
        store.settings_transaction(first, frontend) as publish,
    ):
        publish(js="never published", before_replace=interrupt)
    monkeypatch.setattr(config, "EINK_CONFIG_PATH", str(second))
    assert save({"timezone": "America/Phoenix"}).status_code == 200
    with store.settings_transaction(first, frontend):
        assert config.read_js_config()["timezone"] == "America/Phoenix"
        assert "// partial" not in frontend.read_text()
