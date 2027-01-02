"""Loopback scoreboard for tests that launch the installed Chromium shell."""

import shutil
import threading
from pathlib import Path

import pytest

import dev_server
from api import auth, config_api


@pytest.fixture(autouse=True)
def browser_settings(monkeypatch, tmp_path):
    """Keep browser reads, saves and recovery away from the user's files."""
    monkeypatch.setattr(auth, "PASSWORD_FILE", tmp_path / "no-password")
    src = Path(__file__).resolve().parents[2] / "src"
    backend = shutil.copyfile(src / "eink_config.json", tmp_path / "settings.json")
    frontend = shutil.copyfile(src / "static/js/config.js", tmp_path / "config.js")
    monkeypatch.setattr(config_api, "EINK_CONFIG_PATH", str(backend))
    monkeypatch.setattr(config_api, "JS_CONFIG_PATH", str(frontend))
    monkeypatch.setattr(config_api, "_restart_display_service", lambda: True)
    return backend, frontend


@pytest.fixture(scope="session")
def scoreboard():
    server = dev_server.production_server(0, host="127.0.0.1")

    def close_server():
        # A pooled client can hold a keep-alive socket past the final test.
        for channel in list(server.active_channels.values()):
            channel.close()
        server.close()

    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.effective_port}"
    finally:
        # Close the listener in its own event loop after Chromium disconnects.
        server.trigger.pull_trigger(close_server)
        thread.join(timeout=5)
        server.task_dispatcher.shutdown()
        assert not thread.is_alive()
