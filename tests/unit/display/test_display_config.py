"""The CLI, web server and watchdog should agree from any directory."""

import json
from pathlib import Path
from unittest.mock import Mock, patch

import pytest

import eink_display
import watchdog_monitor
from api import config_api
from display.game_checker import GameChecker
from display.refresh_controller import RefreshController


def test_wrong_working_directory_does_not_swap_in_a_different_config(
    tmp_path, monkeypatch
):
    monkeypatch.delenv("EINK_CONFIG_PATH", raising=False)
    monkeypatch.chdir(tmp_path)
    (tmp_path / "eink_config.json").write_text('{"refresh_interval":70}')
    expected = json.loads(
        Path(eink_display.__file__).with_name("eink_config.json").read_text()
    )
    assert (
        eink_display.load_config()["refresh_interval"] == expected["refresh_interval"]
    )
    assert (
        Path(watchdog_monitor.CONFIG_PATH).resolve()
        == Path(config_api.EINK_CONFIG_PATH).resolve()
    )


def test_cli_uses_environment_unless_explicit_config_overrides_it(
    tmp_path, monkeypatch
):
    default = tmp_path / "custom.json"
    explicit = tmp_path / "chosen.json"
    default.write_text('{"refresh_interval":110}')
    explicit.write_text('{"refresh_interval":120}')
    monkeypatch.setenv("EINK_CONFIG_PATH", str(default))
    for flags, interval in [([], 110), (["--config", str(explicit)], 120)]:
        with (
            patch("sys.argv", ["eink_display.py", "--once", *flags]),
            patch.object(eink_display, "setup_logging"),
            patch.object(eink_display, "EinkDisplayController") as run,
            pytest.raises(SystemExit) as result,
        ):
            eink_display.main()
        assert result.value.code == 0
        assert run.call_args.args[0]["refresh_interval"] == interval


def test_one_shot_reports_unavailable_scores_as_failure(requests_mock):
    checker = GameChecker("http://localhost:5120/display")
    requests_mock.get("http://localhost:5120/api/scores/MLB", status_code=503)
    board = RefreshController({}, checker, Mock())
    assert board.refresh_display() is False
    board.screenshot_controller.take_screenshot.assert_not_called()


def test_service_does_not_override_the_environment_with_a_fixed_file():
    root = Path(__file__).resolve().parents[3]
    lines = [
        line
        for name in ("services/sports-display.service", "scripts/setup-services.sh")
        for line in (root / name).read_text().splitlines()
        if line.startswith("ExecStart=") and "eink_display.py" in line
    ]
    assert lines
    assert all("--config" not in line for line in lines)
