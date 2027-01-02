"""Rehearse switching to a state file and returning to the original pair."""

import json
import os
from pathlib import Path
from unittest.mock import patch

import pytest

from api import config_api as config
from config.settings_store import read_runtime_config
from dev_server import app

pytestmark = pytest.mark.integration


@pytest.fixture
def pair(tmp_path, monkeypatch):
    src = Path(__file__).resolve().parents[2] / "src"
    backend, frontend = tmp_path / "eink_config.json", tmp_path / "config.js"
    backend.write_bytes((src / "eink_config.json").read_bytes())
    frontend.write_bytes((src / "static/js/config.js").read_bytes())
    monkeypatch.setattr(config, "EINK_CONFIG_PATH", str(backend))
    monkeypatch.setattr(config, "JS_CONFIG_PATH", str(frontend))
    monkeypatch.setattr("api.auth.PASSWORD_FILE", tmp_path / "no-password")
    monkeypatch.setattr(config, "_restart_display_service", lambda: True)
    return backend, frontend, tmp_path / "state" / "settings.json"


def test_import_edit_restore(pair, monkeypatch):
    from config.settings_file import import_pair, restore_pair, verify_file

    backend, frontend, state = pair
    config.save_settings({"timezone": "Europe/London", "screensaver_mode": "off"})
    original = backend.read_bytes(), frontend.read_bytes()
    before = config.current_settings()
    import_pair(state)
    assert state.stat().st_mode & 0o777 == 0o600
    verify_file(state)
    with monkeypatch.context() as active:
        active.setattr(config, "EINK_CONFIG_PATH", str(state))
        active.setenv("EINK_CONFIG_PATH", str(state))
        assert config.current_settings() == before
        edits = {
            "favorite_teams": ["Chicago Cubs"],
            "screensaver_mode": "after_last_game",
            "screensaver_feed_type": "photos",
            "refresh_interval": 360,
        }
        assert app.test_client().post("/api/config", json=edits).status_code == 200
        assert read_runtime_config()["refresh_interval"] == 360
        after = config.current_settings()
        assert edits.items() <= after.items()
    assert (backend.read_bytes(), frontend.read_bytes()) == original
    saved = state.read_bytes()
    with pytest.raises(FileExistsError):
        import_pair(state)
    backup = restore_pair(state)
    assert (backup / "eink_config.json").read_bytes() == original[0]
    assert (backup / "config.js").read_bytes() == original[1]
    assert config.current_settings() == after
    assert config.DISPLAY_KEY not in json.loads(backend.read_text())
    assert state.read_bytes() == saved


@pytest.mark.parametrize("bad", ["mismatch", "teams", "flags", "theme"])
def test_refuses_inconsistent_or_unsupported_settings(pair, bad):
    from config.settings_file import import_pair

    backend, frontend, state = pair
    if bad == "mismatch":
        doc = json.loads(backend.read_text())
        doc["screensaver_mode"] = "off"
        backend.write_text(json.dumps(doc))
    else:
        key = {"teams": "mlb:", "flags": "SHOW_STANDINGS:", "theme": "currentTheme ="}[
            bad
        ]
        frontend.write_text(frontend.read_text().replace(key, "missing" + key))
    original = backend.read_bytes(), frontend.read_bytes()
    with pytest.raises(ValueError):
        import_pair(state)
    assert not state.exists()
    assert (backend.read_bytes(), frontend.read_bytes()) == original


def test_failed_restore_does_not_publish_half_a_pair(pair):
    from config.settings_file import import_pair, restore_pair

    backend, frontend, state = pair
    import_pair(state)
    updated = json.loads(state.read_text())
    updated["refresh_interval"] = 120
    state.write_text(json.dumps(updated))
    original = backend.read_bytes(), frontend.read_bytes(), state.read_bytes()
    replace = os.replace

    def interrupt(source, target):
        if target == frontend:
            assert json.loads(backend.read_text())["refresh_interval"] == 120
            raise OSError("disk full")
        replace(source, target)

    with patch("config.settings_store.os.replace", side_effect=interrupt):
        with pytest.raises(OSError):
            restore_pair(state)
    assert (backend.read_bytes(), frontend.read_bytes(), state.read_bytes()) == original


def test_partial_override_keeps_the_display_mode(pair):
    from config.settings_file import import_pair

    backend, _, state = pair
    backend.write_text('{"refresh_interval": 120}')
    original = config.current_settings()
    import_pair(state)
    assert (
        read_runtime_config(state)["screensaver_mode"] == original["screensaver_mode"]
    )


def test_verify_rejects_an_invalid_legacy_override(pair):
    from config.settings_file import main

    backend, _, _ = pair
    backend.write_text('{"refresh_interval": "bad"}')
    with (
        patch("sys.argv", ["settings_file", "verify"]),
        pytest.raises(SystemExit) as exc,
    ):
        main()
    assert exc.value.code == 1


def test_failed_publish_can_be_retried(pair):
    from config.settings_file import import_pair

    _, _, state = pair
    with (
        patch(
            "config.settings_file._sync_directory", side_effect=OSError("sync failed")
        ),
        pytest.raises(OSError),
    ):
        import_pair(state)
    assert not state.exists()
    import_pair(state)
