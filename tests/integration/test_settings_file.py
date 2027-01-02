"""The external settings file supplies the API, scheduler and display module."""

import json
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

import pytest

from api import config_api as config
from api.screensaver_api import get_favorite_teams_from_config
from config.settings_store import read_runtime_config
from dev_server import app

pytestmark = pytest.mark.integration


@pytest.fixture
def settings_file(monkeypatch, tmp_path):
    backend = tmp_path / "settings.json"
    frontend = tmp_path / "config.js"
    src = Path(__file__).resolve().parents[2] / "src"
    frontend.write_bytes((src / "static/js/config.js").read_bytes())
    frontend.chmod(0o444)
    document = json.loads((src / "eink_config.json").read_text())
    document["screensaver_mode"] = "after_last_game"
    document["scoreboard_display"] = {
        "version": 1,
        "favorite_teams": ["Boston Red Sox"],
        "timezone": "Europe/London",
        "theme": "team_colors",
        "show_standings": True,
        "eink_optimized_contrast": False,
    }
    backend.write_text(json.dumps(document))
    monkeypatch.setattr(config, "JS_CONFIG_PATH", str(frontend))
    monkeypatch.setattr(config, "EINK_CONFIG_PATH", str(backend))
    monkeypatch.setenv("EINK_CONFIG_PATH", str(backend))
    monkeypatch.setattr("api.auth.PASSWORD_FILE", tmp_path / "no-password")
    with patch.object(config, "_restart_display_service", return_value=True) as restart:
        yield app.test_client(), backend, frontend, restart


def test_all_views_use_one_file(settings_file):
    client, backend, frontend, restart = settings_file
    template = frontend.read_bytes()
    settings = client.get("/api/config").get_json()
    assert settings["favorite_teams"] == ["Boston Red Sox"]
    assert settings["timezone"] == "Europe/London"
    assert settings["theme"] == "team_colors"
    assert not settings["eink_optimized_contrast"]
    assert settings["show_standings"]
    assert settings["screensaver_mode"] == "after_last_game"
    assert get_favorite_teams_from_config()["mlb"] == settings["favorite_teams"]
    response = client.get("/static/js/config.js")
    assert response.mimetype in ("application/javascript", "text/javascript")
    assert response.cache_control.no_store
    assert "web_server_url" not in response.text
    assert "logging" not in response.text
    assert config._parse_js_config(response.text) == {
        key: settings[key] for key in config.FRONTEND_FIELDS
    }
    assert client.post("/static/js/config.js", json={}).status_code == 405

    edits = {
        "favorite_teams": ["Chicago Cubs"],
        "refresh_interval": 360,
        "show_screensaver": False,
    }
    assert client.post("/api/config", json=edits).status_code == 200
    restart.assert_called_once()
    assert backend.exists() and frontend.read_bytes() == template
    assert read_runtime_config()["refresh_interval"] == 360
    assert read_runtime_config()["screensaver_mode"] == "off"
    assert get_favorite_teams_from_config()["mlb"] == ["Chicago Cubs"]
    module = config._parse_js_config(client.get("/static/js/config.js").text)
    assert module["screensaver_mode"] == "off" and not module["show_screensaver"]
    assert module["timezone"] == "Europe/London"
    assert module["favorite_teams"] == ["Chicago Cubs"]
    assert client.get("/api/config").json["theme"] == "team_colors"


@pytest.mark.parametrize("change", [{"version": 2}, {"theme": "unsupported"}, None])
def test_invalid_file_does_not_fall_back_or_accept_edits(settings_file, change):
    client, backend, _, restart = settings_file
    document = json.loads(backend.read_text())
    if change:
        document["scoreboard_display"].update(change)
    else:
        del document["scoreboard_display"]["favorite_teams"]
    backend.write_text(json.dumps(document))
    before = backend.read_bytes()
    assert client.get("/api/config").status_code == 500
    assert client.get("/static/js/config.js").status_code == 503
    assert client.post("/api/config", json={"theme": "default"}).status_code == 500
    assert backend.read_bytes() == before
    restart.assert_not_called()


def test_interrupted_external_save_preserves_template_and_settings(settings_file):
    client, backend, frontend, restart = settings_file
    before = backend.read_bytes(), frontend.read_bytes()
    with patch("config.settings_store.json.dump", side_effect=OSError("out of space")):
        response = client.post("/api/config", json={"screensaver_mode": "off"})
    assert response.status_code == 500
    assert (backend.read_bytes(), frontend.read_bytes()) == before
    restart.assert_not_called()
    assert client.get("/api/config").json["screensaver_mode"] == "after_last_game"


@pytest.mark.parametrize("imported", [True, False])
def test_older_toggle_cannot_reverse_a_newer_mode(settings_file, imported):
    client, backend, frontend, restart = settings_file
    if not imported:
        document = json.loads(backend.read_text())
        del document["scoreboard_display"]
        backend.write_text(json.dumps(document))
        frontend.chmod(0o644)
    page = uuid4().hex

    def save(edit, **values):
        response = client.post(
            "/api/config", json=values, headers={"X-Settings-Edit": f"{page}/{edit}"}
        )
        assert response.status_code == 200
        return response.json["updated"]

    save(2, screensaver_mode="off")
    assert save(1, show_screensaver=True, timezone="America/Phoenix") == ["timezone"]
    assert read_runtime_config()["screensaver_mode"] == "off"
    settings = client.get("/api/config").json
    assert not settings["show_screensaver"]
    assert settings["timezone"] == "America/Phoenix"
    restart.assert_called_once()
