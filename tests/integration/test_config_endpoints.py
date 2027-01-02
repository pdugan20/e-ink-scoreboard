"""
Integration tests for the configuration API endpoints.

Tests the full request/response cycle through the Flask app.
"""

import json
import os
import sys
from unittest.mock import patch

import pytest

# Add src to path for imports
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "../../src"))

from api import config_api  # noqa: E402
from dev_server import app  # noqa: E402

SAMPLE_JS_CONFIG = """\
// Configuration and feature flags

// Feature flags
export const FEATURE_FLAGS = {
  SHOW_STANDINGS: false,
  EINK_OPTIMIZED_CONTRAST: true,
  SHOW_SCREENSAVER: true,
};

// Favorite team configuration
export const favoriteTeams = {
  mlb: ['Seattle Mariners'],
  nfl: null,
  cfb: null,
};

// Timezone constants
export const TIMEZONES = {
  EASTERN: 'America/New_York',
  CENTRAL: 'America/Chicago',
  MOUNTAIN: 'America/Denver',
  PACIFIC: 'America/Los_Angeles',
  ARIZONA: 'America/Phoenix',
  ALASKA: 'America/Anchorage',
  HAWAII: 'Pacific/Honolulu',
};

// Timezone configuration
export const displayTimezone = TIMEZONES.PACIFIC;

// Theme constants
export const THEMES = {
  DEFAULT: 'default',
  TEAM_COLORS: 'team_colors',
  MLB_SCOREBOARD: 'mlb_scoreboard',
};

// Theme configuration
export const currentTheme = THEMES.DEFAULT;
"""

SAMPLE_EINK_CONFIG = {
    "web_server_url": "http://localhost:5001/display",
    "refresh_interval": 360,
    "display_width": 800,
    "display_height": 480,
}


@pytest.fixture
def client(tmp_path):
    """Create a Flask test client with temporary config files."""
    js_path = tmp_path / "config.js"
    js_path.write_text(SAMPLE_JS_CONFIG)
    eink_path = tmp_path / "eink_config.json"
    eink_path.write_text(json.dumps(SAMPLE_EINK_CONFIG, indent=2))

    original_js = config_api.JS_CONFIG_PATH
    original_eink = config_api.EINK_CONFIG_PATH
    config_api.JS_CONFIG_PATH = str(js_path)
    config_api.EINK_CONFIG_PATH = str(eink_path)

    app.config["TESTING"] = True
    with app.test_client() as client:
        yield client

    config_api.JS_CONFIG_PATH = original_js
    config_api.EINK_CONFIG_PATH = original_eink


@pytest.mark.integration
class TestGetConfig:
    """Integration tests for GET /api/config"""

    def test_returns_merged_config(self, client):
        response = client.get("/api/config")
        assert response.status_code == 200
        data = response.get_json()

        assert data["refresh_interval"] == 360
        assert data["favorite_teams"] == ["Seattle Mariners"]
        assert data["timezone"] == "America/Los_Angeles"
        assert data["theme"] == "default"
        assert data["show_screensaver"] is True

    def test_includes_available_options(self, client):
        response = client.get("/api/config")
        data = response.get_json()

        assert "available_teams" in data
        assert len(data["available_teams"]) == 30
        assert "Seattle Mariners" in data["available_teams"]
        assert "available_timezones" in data
        assert "available_themes" in data


@pytest.mark.integration
class TestPostConfig:
    """Integration tests for POST /api/config"""

    def test_updates_single_field(self, client):
        response = client.post(
            "/api/config",
            json={"theme": "team_colors"},
            content_type="application/json",
        )
        assert response.status_code == 200

        # Verify it persisted
        get_response = client.get("/api/config")
        data = get_response.get_json()
        assert data["theme"] == "team_colors"

    def test_updates_multiple_fields(self, client):
        response = client.post(
            "/api/config",
            json={
                "timezone": "America/New_York",
                "refresh_interval": 900,
                "show_screensaver": False,
            },
            content_type="application/json",
        )
        assert response.status_code == 200

        data = client.get("/api/config").get_json()
        assert data["timezone"] == "America/New_York"
        assert data["refresh_interval"] == 900
        assert data["show_screensaver"] is False

    def test_rejects_invalid_data(self, client):
        response = client.post(
            "/api/config",
            json={"refresh_interval": 5},
            content_type="application/json",
        )
        assert response.status_code == 400
        data = response.get_json()
        assert "error" in data

    def test_rejects_invalid_team(self, client):
        response = client.post(
            "/api/config",
            json={"favorite_teams": ["Fake Team"]},
            content_type="application/json",
        )
        assert response.status_code == 400

    def test_rejects_empty_body(self, client):
        response = client.post(
            "/api/config",
            data="",
            content_type="application/json",
        )
        assert response.status_code == 400

    def test_preserves_unmodified_fields(self, client):
        # Change only the theme
        client.post(
            "/api/config",
            json={"theme": "mlb_scoreboard"},
            content_type="application/json",
        )

        # Other fields should be unchanged
        data = client.get("/api/config").get_json()
        assert data["theme"] == "mlb_scoreboard"
        assert data["favorite_teams"] == ["Seattle Mariners"]
        assert data["timezone"] == "America/Los_Angeles"
        assert data["refresh_interval"] == 360


@pytest.mark.integration
class TestGetStatus:
    """Integration tests for GET /api/config/status"""

    def test_returns_status(self, client):
        response = client.get("/api/config/status")
        assert response.status_code == 200
        data = response.get_json()

        assert "server_uptime" in data
        assert isinstance(data["server_uptime"], int)
        assert "screenshot_age" in data


@pytest.mark.integration
class TestGetServicesStatus:
    """Integration tests for GET /api/services/status"""

    @patch("api.config_api._get_screenshot_age", return_value=120)
    def test_returns_services_when_systemctl_available(self, mock_age, client):
        mock_result = type("Result", (), {"stdout": "active\n", "returncode": 0})()
        mock_show = type(
            "Result",
            (),
            {
                "stdout": "ActiveEnterTimestamp=Mon 2025-01-01 12:00:00 UTC",
                "returncode": 0,
            },
        )()

        def fake_run(cmd, **kwargs):
            if "is-active" in cmd:
                return mock_result
            if "show" in cmd:
                return mock_show
            return mock_result

        with patch("subprocess.run", side_effect=fake_run):
            response = client.get("/api/services/status")

        assert response.status_code == 200
        data = response.get_json()
        assert "services" in data
        assert "sports-server" in data["services"]
        assert data["services"]["sports-server"]["status"] == "active"
        assert "server_uptime" in data
        assert "screenshot_age" in data

    def test_returns_503_when_systemctl_missing(self, client):
        with patch("subprocess.run", side_effect=FileNotFoundError):
            response = client.get("/api/services/status")
        assert response.status_code == 503


@pytest.mark.integration
class TestRestartService:
    """Integration tests for POST /api/services/restart"""

    def test_restart_allowed_service(self, client):
        mock_result = type(
            "Result", (), {"stdout": "", "stderr": "", "returncode": 0}
        )()
        with patch("subprocess.run", return_value=mock_result):
            response = client.post(
                "/api/services/restart",
                json={"service": "sports-display"},
                content_type="application/json",
            )
        assert response.status_code == 200
        data = response.get_json()
        assert data["status"] == "ok"
        assert data["service"] == "sports-display"

    def test_restart_watchdog_service(self, client):
        mock_result = type(
            "Result", (), {"stdout": "", "stderr": "", "returncode": 0}
        )()
        with patch("subprocess.run", return_value=mock_result):
            response = client.post(
                "/api/services/restart",
                json={"service": "sports-watchdog"},
                content_type="application/json",
            )
        assert response.status_code == 200

    def test_rejects_disallowed_service(self, client):
        response = client.post(
            "/api/services/restart",
            json={"service": "sports-server"},
            content_type="application/json",
        )
        assert response.status_code == 400
        data = response.get_json()
        assert "not allowed" in data["error"]

    def test_rejects_arbitrary_service(self, client):
        response = client.post(
            "/api/services/restart",
            json={"service": "sshd"},
            content_type="application/json",
        )
        assert response.status_code == 400

    def test_handles_restart_failure(self, client):
        mock_result = type(
            "Result", (), {"stdout": "", "stderr": "Failed to restart", "returncode": 1}
        )()
        with patch("subprocess.run", return_value=mock_result):
            response = client.post(
                "/api/services/restart",
                json={"service": "sports-display"},
                content_type="application/json",
            )
        assert response.status_code == 500
        data = response.get_json()
        assert "Failed to restart" in data["error"]

    def test_handles_timeout(self, client):
        import subprocess

        with patch("subprocess.run", side_effect=subprocess.TimeoutExpired("cmd", 30)):
            response = client.post(
                "/api/services/restart",
                json={"service": "sports-display"},
                content_type="application/json",
            )
        assert response.status_code == 504

    def test_defaults_to_display_service(self, client):
        mock_result = type(
            "Result", (), {"stdout": "", "stderr": "", "returncode": 0}
        )()
        with patch("subprocess.run", return_value=mock_result) as mock_run:
            response = client.post(
                "/api/services/restart",
                json={},
                content_type="application/json",
            )
        assert response.status_code == 200
        mock_run.assert_called_once()
        assert "sports-display.service" in mock_run.call_args[0][0]


@pytest.mark.integration
def test_custom_screenshot_age(client, tmp_path, monkeypatch):
    monkeypatch.delenv("EINK_SCREENSHOT_PATH", raising=False)
    image = tmp_path / "custom.png"
    image.touch()
    config_api.write_eink_config({"screenshot_path": str(image)})
    with patch("api.config_api._get_service_status", return_value={}):
        assert client.get("/api/config/status").get_json()["screenshot_age"] == 0


@pytest.mark.integration
def test_mode_change_alone_reloads_scheduler(client):
    with patch("api.config_api._restart_display_service", return_value=True) as restart:
        response = client.post("/api/config", json={"screensaver_mode": "off"})
    assert response.status_code == 200
    restart.assert_called_once_with()


@pytest.mark.parametrize(
    "payload",
    [
        {"theme": "default", "refresh_minutes": 5},
        {"timezone": "America/Seattle"},
        {"timezone": []},
        {"theme": {}},
        {"screensaver_mode": []},
        {"refresh_interval": 3600.8},
        {"refresh_interval": 120.1},
        {"refresh_interval": True},
        ["theme"],
    ],
)
def test_bad_config_is_a_client_error_without_a_save(client, payload):
    before = client.get("/api/config").get_json()
    with patch.object(config_api, "_restart_display_service") as restart:
        assert client.post("/api/config", json=payload).status_code == 400
    assert client.get("/api/config").get_json() == before
    restart.assert_not_called()


def test_padres_and_custom_values_round_trip(client):
    changes = {
        "favorite_teams": ["San Diego Padres"],
        "timezone": "Europe/London",
        "refresh_interval": 120,
    }
    with patch.object(config_api, "_restart_display_service", return_value=True):
        assert client.post("/api/config", json=changes).status_code == 200
    saved = client.get("/api/config").get_json()
    for key, value in changes.items():
        assert saved[key] == value


def test_legacy_flag_updates_both_modes_and_reloads(client):
    with patch.object(
        config_api, "_restart_display_service", return_value=True
    ) as restart:
        for flag, mode in [(False, "off"), (True, "no_games")]:
            assert (
                client.post("/api/config", json={"show_screensaver": flag}).status_code
                == 200
            )
            assert config_api.read_eink_config()["screensaver_mode"] == mode
            frontend = config_api.read_js_config()
            assert frontend["screensaver_mode"] == mode
            assert frontend["show_screensaver"] is flag
        assert restart.call_count == 2


def test_multiline_favorites_match_feed_after_edit(client):
    from pathlib import Path

    from api.screensaver_api import get_favorite_teams_from_config

    js = Path(config_api.JS_CONFIG_PATH)
    names = ["Seattle Mariners", "Boston Red Sox", "New York Yankees"]
    literal = "[\n" + ",\n".join(repr(name) for name in names) + ",\n]"
    js.write_text(
        js.read_text()
        .replace("['Seattle Mariners']", literal)
        .replace("nfl: null", "nfl: ['Buffalo Bills']")
    )
    assert client.get("/api/config").get_json()["favorite_teams"] == names
    assert get_favorite_teams_from_config()["mlb"] == names
    assert (
        client.post("/api/config", json={"favorite_teams": names[:2]}).status_code
        == 200
    )
    updated = get_favorite_teams_from_config()
    assert updated["mlb"] == names[:2]
    assert updated["nfl"] == ["Buffalo Bills"]


def test_conflicting_screensaver_fields_cannot_report_success(client):
    with patch.object(
        config_api, "_restart_display_service", return_value=True
    ) as restart:
        response = client.post(
            "/api/config",
            json={"show_screensaver": False, "screensaver_mode": "no_games"},
        )
    assert response.status_code == 400
    restart.assert_not_called()


def test_custom_settings_remain_selected_on_the_page(client):
    with patch.object(config_api, "_restart_display_service", return_value=True):
        client.post(
            "/api/config", json={"timezone": "Europe/London", "refresh_interval": 120}
        )
    html = client.get("/settings").get_data(as_text=True)
    assert 'value="Europe/London" selected' in html
    assert 'value="120" selected' in html


def test_older_request_cannot_undo_a_page_exit_save(client):
    from uuid import uuid4

    page = uuid4().hex
    with patch.object(
        config_api, "_restart_display_service", return_value=True
    ) as restart:
        for revision, interval in [(2, 120), (1, 900)]:
            response = client.post(
                "/api/config",
                json={"refresh_interval": interval},
                headers={"X-Settings-Edit": f"{page}/{revision}"},
            )
            assert response.status_code == 200
    assert client.get("/api/config").json["refresh_interval"] == 120
    restart.assert_called_once()


def test_late_different_field_survives_reordered_navigation(client):
    from uuid import uuid4

    page = uuid4().hex
    for revision, values in [
        (2, {"timezone": "America/Chicago"}),
        (1, {"timezone": "America/Denver", "show_standings": True}),
    ]:
        assert (
            client.post(
                "/api/config",
                json=values,
                headers={"X-Settings-Edit": f"{page}/{revision}"},
            ).status_code
            == 200
        )
    saved = client.get("/api/config").json
    assert saved["timezone"] == "America/Chicago"
    assert saved["show_standings"] is True
