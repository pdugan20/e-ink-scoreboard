"""A preview's source and revert must match the current request."""

import json
from unittest.mock import Mock, patch

import pytest

import eink_display
from api import config_api, display_api
from dev_server import app


@pytest.mark.parametrize(
    "query,expected",
    [
        ("test=true", "test"),
        ("screensaver=true", "screensaver"),
        ("mode=test", "test"),
        ("mode=screensaver", "screensaver"),
        ("test=false", "live"),
        ("mode=live&test=true", "live"),
    ],
)
def test_display_and_once_use_the_same_mode(query, expected):
    page = app.test_client().get(f"/display?{query}")
    assert f'data-mode="{expected}"' in page.get_data(as_text=True)
    with (
        patch(
            "sys.argv",
            [
                "eink_display.py",
                "--once",
                "--url",
                f"http://localhost:5120/display?{query}",
            ],
        ),
        patch.object(eink_display, "setup_logging"),
        patch.object(eink_display, "EinkDisplayController") as controller,
        pytest.raises(SystemExit) as result,
    ):
        eink_display.main()
    assert result.value.code == 0
    controller.return_value.refresh_display.assert_called_once_with(
        force_update=expected != "live"
    )


def test_view_display_opens_live_board():
    page = app.test_client().get("/settings")
    assert 'href="/display" class="back-link">View Display' in page.get_data(
        as_text=True
    )


@pytest.fixture
def previews(tmp_path, monkeypatch):
    config = tmp_path / "eink_config.json"
    config.write_text(
        json.dumps(
            {"web_server_url": "http://localhost:5120/display?size=small&test=true"}
        )
    )
    monkeypatch.setattr(config_api, "EINK_CONFIG_PATH", str(config))
    timers = []

    def timer(seconds, fire):
        handle = Mock(fire=fire, seconds=seconds)
        timers.append(handle)
        return handle

    monkeypatch.setattr(display_api, "_active_timer", None)
    with (
        patch.object(display_api.threading, "Timer", side_effect=timer),
        patch.object(display_api.subprocess, "Popen") as launch,
    ):
        yield app.test_client(), timers, launch, config


def test_old_revert_cannot_overwrite_new_preview(previews):
    client, timers, launch, _ = previews
    for mode in ("test", "screensaver"):
        assert (
            client.post("/api/display/preview", json={"mode": mode}).status_code == 200
        )
    timers[0].cancel.assert_called_once()
    timers[0].fire()
    assert launch.call_count == 2
    timers[1].fire()
    assert launch.call_count == 3
    assert display_api._active_timer is None


def test_preview_and_revert_use_the_configured_server(previews):
    client, timers, launch, config = previews
    assert (
        client.post("/api/display/preview", json={"mode": "screensaver"}).status_code
        == 200
    )
    timers[0].fire()
    for call, extra in zip(
        launch.call_args_list, ["&mode=screensaver", ""], strict=True
    ):
        args = call.args[0]
        assert args[args.index("--config") + 1] == str(config)
        assert (
            args[args.index("--url") + 1]
            == "http://localhost:5120/display?size=small" + extra
        )
