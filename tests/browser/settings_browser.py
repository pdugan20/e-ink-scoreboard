"""The settings page must remain useful on a LAN without internet access."""

import shutil
from pathlib import Path

import pytest
from playwright.sync_api import expect, sync_playwright

from api import auth, config_api

pytestmark = [pytest.mark.integration, pytest.mark.requires_browser]


def test_status_polls_without_external_scripts(scoreboard, monkeypatch, tmp_path):
    monkeypatch.setattr(auth, "PASSWORD_FILE", tmp_path / "no-password")
    src = Path(__file__).resolve().parents[2] / "src"
    backend = shutil.copyfile(src / "eink_config.json", tmp_path / "settings.json")
    frontend = shutil.copyfile(src / "static/js/config.js", tmp_path / "config.js")
    monkeypatch.setattr(config_api, "EINK_CONFIG_PATH", str(backend))
    monkeypatch.setattr(config_api, "JS_CONFIG_PATH", str(frontend))
    external = []
    polls = []

    def local_only(route):
        url = route.request.url
        if not url.startswith(f"{scoreboard}/"):
            external.append(url)
            route.abort()
        elif url == f"{scoreboard}/api/config/status":
            polls.append(url)
            route.fulfill(
                json={
                    "server_uptime": 60 * len(polls),
                    "screenshot_age": 0,
                    "services": {"sports-display": "active"},
                }
            )
        elif url.startswith(f"{scoreboard}/api/"):
            # Keep Wi-Fi discovery and update checks inside the fixture.
            route.fulfill(json={})
        else:
            route.continue_()

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        try:
            page = browser.new_page()
            page.route("**/*", local_only)
            page.clock.install()
            page.goto(f"{scoreboard}/settings")
            status = page.locator("#status-content")
            expect(status).to_contain_text("0h 1m")
            expect(status).to_contain_text("sports-display")
            page.clock.fast_forward(10_500)
            expect(status).to_contain_text("0h 2m")
            assert not external
        finally:
            browser.close()
