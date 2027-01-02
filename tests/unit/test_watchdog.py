"""Exercise real watchdog decisions without invoking any host service."""

import json
import os
import time
from unittest.mock import Mock

import pytest

from src import watchdog_monitor as wd


@pytest.fixture
def monitor(tmp_path, monkeypatch):
    for key in ("SCREENSHOT", "LOG", "HEARTBEAT", "CONFIG"):
        path = str(tmp_path / key)
        monkeypatch.setattr(wd, key + "_PATH", path)
        monkeypatch.delenv("EINK_" + key + "_PATH", raising=False)
    (tmp_path / "CONFIG").write_text('{"refresh_interval":360}')
    (tmp_path / "HEARTBEAT").write_text(str(time.time()))
    monkeypatch.setattr(wd.time, "sleep", Mock())
    monkeypatch.setattr(wd.subprocess, "run", Mock(return_value=Mock(returncode=0)))
    monitor = wd.WatchdogMonitor()
    monitor.startup_time -= 10000
    monitor.check_process_and_resources = Mock(return_value=(True, True))
    return monitor


def test_static_board_expires_when_scheduler_stops(monitor, tmp_path):
    for name in ("SCREENSHOT", "LOG"):
        path = tmp_path / name
        path.touch()
        os.utime(path, (1, 1))
    heartbeat = tmp_path / "HEARTBEAT"
    heartbeat.write_text(json.dumps({"idle_until": time.time() + 360}))
    for _ in range(6):
        assert monitor.run_checks()
    heartbeat.write_text(json.dumps({"idle_until": time.time() - 1}))
    assert not monitor.run_checks()


def test_missing_capture_counts_failures_and_recovers(monitor, tmp_path):
    assert [monitor.run_checks() for _ in range(3)] == [True, True, False]
    (tmp_path / "SCREENSHOT").touch()
    for _ in range(10):
        assert monitor.run_checks()
        assert monitor.consecutive_failures == 0


def test_reload_interval_and_paths(monitor, tmp_path):
    capture = tmp_path / "custom.png"
    log = tmp_path / "custom.log"
    (tmp_path / "CONFIG").write_text(
        json.dumps(
            {
                "refresh_interval": 1800,
                "screenshot_path": str(capture),
                "logging": {"log_file": str(log)},
            }
        )
    )
    capture.touch()
    log.touch()
    prev = time.time() - 1500
    os.utime(capture, (prev, prev))
    monitor.run_checks()
    assert monitor.refresh_interval == 1800
    assert monitor.check_screenshot_age()
    os.utime(log, (1, 1))
    assert not monitor.check_log_activity()
    (tmp_path / "CONFIG").write_text("{")
    monitor.run_checks()
    assert monitor.refresh_interval == 1800


def test_reboot_only_after_three_completed_restarts(monitor):
    for _ in range(4):
        monitor.force_restart("simulated")
    commands = [c.args[0][1] for c in wd.subprocess.run.call_args_list]
    assert commands == ["/usr/bin/systemctl"] * 3 + ["/usr/sbin/reboot"]


def test_failed_restart_keeps_failure_state(monitor):
    before = monitor.startup_time
    monitor.consecutive_failures = 4
    wd.subprocess.run.return_value = Mock(returncode=1, stderr="failed")
    monitor.force_restart("simulated")
    assert monitor.consecutive_failures == 4
    assert monitor.startup_time == before
    assert monitor.should_restart()
    assert not monitor.restart_timestamps
    wd.time.sleep.assert_not_called()


def test_upstream_outage_at_boot_does_not_trigger_reboot(monitor, tmp_path):
    heartbeat = tmp_path / "HEARTBEAT"
    heartbeat.write_text(
        json.dumps({"idle_until": time.time() + 360, "waiting_for_scores": True})
    )
    assert all(monitor.run_checks() for _ in range(5))
    heartbeat.write_text(
        json.dumps({"idle_until": time.time() - 1, "waiting_for_scores": True})
    )
    assert not all(monitor.run_checks() for _ in range(5))
