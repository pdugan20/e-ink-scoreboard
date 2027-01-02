"""Exercise the actual display subprocess, including the bundled JS and CSS."""

import json
import subprocess
import sys
from pathlib import Path
from unittest.mock import Mock

import pytest
import requests
from flask import request, request_finished
from PIL import Image

import dev_server

SRC = Path(__file__).resolve().parents[2] / "src"
pytestmark = [pytest.mark.integration, pytest.mark.requires_browser]


@pytest.mark.parametrize("unavailable", [False, True], ids=["scores", "http-503"])
def test_screenshot_worker(scoreboard, tmp_path, monkeypatch, unavailable):
    games = json.loads((SRC / "test-data/mlb-all-final.json").read_text())
    scores = Mock(return_value=(games, True))
    if unavailable:
        scores.side_effect = requests.ConnectionError("fixture outage")
    monkeypatch.setattr(dev_server, "fetch_mlb_schedule", scores)
    monkeypatch.setattr(
        dev_server, "get_screensaver_data_with_fallback", Mock(return_value={})
    )
    frame = tmp_path / "scores.png"
    config = {
        "web_server_url": f"{scoreboard}/display",
        "display_width": 800,
        "display_height": 480,
        "screenshot_path": str(frame),
    }
    statuses = []

    def record_scores(sender, response, **kwargs):
        if request.path == "/api/scores/MLB":
            statuses.append(response.status_code)

    with request_finished.connected_to(record_scores, dev_server.app):
        result = subprocess.run(
            [sys.executable, SRC / "display/screenshot_worker.py", json.dumps(config)],
            capture_output=True,
            text=True,
            timeout=50,
        )
    assert statuses == [503 if unavailable else 200], result.stderr
    if unavailable:
        assert result.returncode == 1, result.stderr
        assert "Unable to load scores" in result.stderr
        assert not frame.exists()
        return

    assert result.returncode == 0, result.stderr
    with Image.open(frame) as image:
        assert image.size == (800, 480)
        # Sample inside each card so borders and logos alone cannot pass.
        for row in range(5):
            for column in range(3):
                x, y = 259 * column, 90 + 78 * row
                for left, right in [(55, 150), (158, 204)]:  # Team names and scores
                    cell = image.crop((x + left, y, x + right, y + 43)).convert("L")
                    low, high = cell.getextrema()
                    assert high - low > 50, (row, column, left)
