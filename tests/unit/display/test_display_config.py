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


@pytest.mark.parametrize("override", ["path", "environment"])
def test_missing_explicit_file_stops_before_launch(tmp_path, monkeypatch, override):
    missing = str(tmp_path / "missing-file.json")
    args = ["eink_display.py", "--once", "--force"]
    if override == "path":
        args += ["--config", missing]
    else:
        monkeypatch.setenv("EINK_CONFIG_PATH", missing)
    with (
        patch("sys.argv", args),
        patch.object(eink_display, "setup_logging"),
        patch.object(eink_display, "EinkDisplayController") as run,
        pytest.raises(SystemExit) as result,
    ):
        eink_display.main()
    assert result.value.code != 0
    run.assert_not_called()


def test_continuous_server_timeout_exits_unsuccessfully():
    with (
        patch("sys.argv", ["eink_display.py"]),
        patch.object(eink_display, "setup_logging"),
        patch.object(eink_display, "EinkDisplayController") as run,
        pytest.raises(SystemExit) as result,
    ):
        run.return_value.run_continuous.return_value = False
        eink_display.main()
    assert result.value.code != 0


def test_fresh_heartbeat_reports_the_actual_running_settings(tmp_path, monkeypatch):
    for key in ("EINK_LOG_PATH", "EINK_SCREENSHOT_PATH"):
        monkeypatch.delenv(key, raising=False)
    heartbeat = tmp_path / "heartbeat"
    monkeypatch.setattr(watchdog_monitor, "HEARTBEAT_PATH", str(heartbeat))
    capture, log = str(tmp_path / "panel.png"), str(tmp_path / "panel.log")
    running = eink_display.EinkDisplayController(
        {
            **eink_display.CONFIG,
            "screenshot_path": capture,
            "logging": {"log_file": log},
            "refresh_interval": 1400,
        }
    )
    try:
        heartbeat.write_text(json.dumps(running.heartbeat()))
        monitor = watchdog_monitor.WatchdogMonitor()
        assert monitor.check_heartbeat()
        assert (
            monitor.screenshot_path,
            monitor.log_path,
            monitor.refresh_interval,
        ) == (capture, log, 1400)
    finally:
        running.cleanup()
