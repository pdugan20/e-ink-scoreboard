"""Loopback scoreboard for tests that launch the installed Chromium shell."""

import threading

import pytest

import dev_server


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
