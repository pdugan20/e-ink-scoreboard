"""Loopback scoreboard for tests that launch the installed Chromium shell."""

import threading

import pytest
from werkzeug.serving import make_server

import dev_server


@pytest.fixture(scope="session")
def scoreboard():
    dev_server.setup_static_routes(dev_server.app)
    with make_server("127.0.0.1", 0, dev_server.app, threaded=True) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}"
        finally:
            server.shutdown()
            thread.join(timeout=5)
            assert not thread.is_alive()
