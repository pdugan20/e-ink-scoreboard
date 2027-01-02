"""The settings page must remain useful on a LAN without internet access."""

import json

import pytest
from playwright.sync_api import expect, sync_playwright

from api import config_api

pytestmark = [pytest.mark.integration, pytest.mark.requires_browser]


def test_status_polls_without_external_scripts(scoreboard):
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


def test_saved_time_zone_reaches_the_display(scoreboard, browser_settings):
    backend, frontend = browser_settings
    template = frontend.read_bytes()
    settings = config_api.read_js_config() | {"timezone": "Europe/London"}
    document = config_api.settings_document(json.loads(backend.read_text()), settings)
    backend.write_text(json.dumps(document))

    def fixture(route):
        if route.request.url == f"{scoreboard}/api/config":
            route.continue_()
        else:
            route.fulfill(json={})

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        try:
            page = browser.new_page()
            page.route("**/api/**", fixture)
            page.goto(f"{scoreboard}/settings")
            selector = page.locator('select[name="timezone"]')
            expect(selector).to_have_value("Europe/London")
            with page.expect_response(
                f"{scoreboard}/api/config", timeout=5000
            ) as saved:
                selector.select_option("America/Chicago")
            assert saved.value.ok
            page.goto(f"{scoreboard}/display?mode=test")
            zone = page.evaluate(
                "async () => (await import('/static/js/config.js')).displayTimezone"
            )
            assert zone == "America/Chicago"
            assert frontend.read_bytes() == template
        finally:
            browser.close()
