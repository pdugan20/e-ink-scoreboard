"""A retry, live poll, and preview must keep their own frame."""

import json
from pathlib import Path
from unittest.mock import patch

import pytest
from PIL import Image

from display.screenshot_controller import ScreenshotController
from display.screenshot_worker import take_screenshot


@pytest.fixture
def config(tmp_path):
    return {
        "web_server_url": "http://localhost/display",
        "screenshot_path": str(tmp_path / "status.png"),
        "display_width": 2,
        "display_height": 2,
    }


def test_live_and_preview_process_their_own_frames(config):
    live = ScreenshotController(config)
    preview = ScreenshotController(config, test_mode=True)

    def capture(cmd, **kwargs):
        color = "red" if kwargs["check_resources"] else "blue"
        Image.new("RGB", (2, 2), color).save(json.loads(cmd[-1])["screenshot_path"])
        return True, "", ""

    with patch("display.subprocess_guardian.run_safe_subprocess", side_effect=capture):
        assert live._screenshot_subprocess()
        assert preview._screenshot_subprocess()
        assert live.process_image().getpixel((0, 0)) == (255, 0, 0)
        assert preview.process_image().getpixel((0, 0)) == (0, 0, 255)
        with Image.open(config["screenshot_path"]) as latest:
            assert latest.getpixel((0, 0)) == (0, 0, 255)


@pytest.mark.parametrize("success", [False, True])
def test_partial_image_never_replaces_last_good_frame(config, tmp_path, success):
    status = Path(config["screenshot_path"])
    status.write_bytes(b"previous image")

    def broken(cmd, **kwargs):
        Path(json.loads(cmd[-1])["screenshot_path"]).write_bytes(b"partial")
        return success, "", ""

    with patch("display.subprocess_guardian.run_safe_subprocess", side_effect=broken):
        assert not ScreenshotController(config)._screenshot_subprocess()
    assert status.read_bytes() == b"previous image"
    assert list(tmp_path.iterdir()) == [status]


def test_overlapping_display_jobs_can_each_open_their_file(config, tmp_path):
    controller = ScreenshotController(config)
    paths = []
    pixels = []

    def display(cmd, **kwargs):
        path = Path(json.loads(cmd[-1])["screenshot_path"])
        paths.append(path)
        if len(paths) == 1:
            assert controller._update_display_subprocess(
                Image.new("RGB", (2, 2), "blue")
            )
        with Image.open(path) as image:
            pixels.append(image.getpixel((0, 0)))
        return True, "", ""

    with patch("display.subprocess_guardian.run_safe_subprocess", side_effect=display):
        assert controller._update_display_subprocess(Image.new("RGB", (2, 2), "red"))
    assert pixels == [(0, 0, 255), (255, 0, 0)]
    assert not list(tmp_path.iterdir())


def test_failed_display_cleans_up_its_input(config, tmp_path):
    with patch("display.subprocess_guardian.run_safe_subprocess", side_effect=OSError):
        assert not ScreenshotController(config)._update_display_subprocess(
            Image.new("RGB", (2, 2))
        )
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize(
    "failure", ["http", "score-error", "timeout", "image-timeout", None]
)
def test_capture_requires_rendered_content(config, failure):
    with (
        patch("playwright.sync_api.sync_playwright") as playwright,
        patch("display.browser_cleanup.BrowserCleanup.stop_browser_children"),
        patch("display.screenshot_worker.signal.signal"),
        patch("display.screenshot_worker.signal.alarm"),
        patch("display.screenshot_worker.time.sleep"),
    ):
        browser = (
            playwright.return_value.__enter__.return_value.chromium.launch.return_value
        )
        page = browser.new_page.return_value
        page.goto.return_value.ok = failure != "http"
        page.query_selector.side_effect = lambda selector: (
            (failure == "score-error" and ".score-error" in selector)
            or (failure == "image-timeout" and selector == ".screensaver-container")
        )
        if failure == "timeout":
            page.wait_for_selector.side_effect = TimeoutError
        if failure == "image-timeout":
            page.wait_for_selector.side_effect = [None, TimeoutError]
        result = take_screenshot(json.dumps(config))
        if failure:
            assert result != 0
            page.screenshot.assert_not_called()
        else:
            assert result == 0
            page.screenshot.assert_called_once()
            selector = page.wait_for_selector.call_args.args[0]
            for expected in (
                ".game-pill",
                ".no-games-message",
                ".screensaver-container",
            ):
                assert expected in selector
            assert "#games > div" not in selector
