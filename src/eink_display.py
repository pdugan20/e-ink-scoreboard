#!/usr/bin/env python3
"""
Direct eink display controller for E-Ink Scoreboard
Works on both Mac (for testing) and Raspberry Pi (with actual eink display)
"""

import json
import logging
import os
import sys
import tempfile
import time
from pathlib import Path
from urllib.parse import urlsplit

import requests

# Try to import systemd notifier for watchdog
try:
    from systemd import daemon

    SYSTEMD_AVAILABLE = True
except ImportError:
    SYSTEMD_AVAILABLE = False

# Import our modular display components
from config.display_mode import display_mode
from config.settings_store import read_runtime_config
from display.game_checker import GameChecker
from display.refresh_controller import RefreshController
from display.screenshot_controller import ScreenshotController
from utils.logging_config import display_log_path, setup_logging

logger = logging.getLogger(__name__)

# Default configuration (will be overridden by config file)
CONFIG = {
    "web_server_url": "http://localhost:5001/display",
    "screenshot_path": "/tmp/sports_display.png",
    "display_width": 800,
    "display_height": 480,
    "screenshot_scale": 1,
    "refresh_interval": 360,
    "apply_dithering": False,
    "dither_saturation": 0.8,
    "max_retries": 3,
    "retry_delay": 5,
}


class EinkDisplayController:
    def __init__(self, config=None, test_mode=False):
        self.config = (config or CONFIG).copy()
        self.config["screenshot_path"] = os.path.expanduser(
            os.environ.get(
                "EINK_SCREENSHOT_PATH",
                self.config.get("screenshot_path", CONFIG["screenshot_path"]),
            )
        )

        # Initialize modular components
        self.game_checker = GameChecker(self.config["web_server_url"])
        self.screenshot_controller = ScreenshotController(
            self.config, test_mode=test_mode
        )
        self.refresh_controller = RefreshController(
            self.config, self.game_checker, self.screenshot_controller
        )

    def wait_for_server(self, timeout=60):
        """Wait for the web server to be available"""
        logger.info(f"Waiting for server - {self.config['web_server_url']}")
        start_time = time.time()

        while time.time() - start_time < timeout:
            try:
                response = requests.get(self.config["web_server_url"], timeout=5)
                if response.status_code == 200:
                    logger.info("Server ready")
                    return True
            except requests.RequestException:
                pass

            time.sleep(2)

        logger.error(f"Server timeout - {timeout}s")
        return False

    def refresh_display(self, force_update=False):
        """Complete refresh cycle: screenshot -> process -> display"""
        return self.refresh_controller.refresh_display(force_update)

    def heartbeat(self):
        """Tell the monitor which paths and interval this process actually uses."""
        return {
            "idle_until": self.refresh_controller.idle_until,
            "waiting_for_scores": self.refresh_controller.waiting_for_scores,
            "runtime": {
                "refresh_interval": self.config["refresh_interval"],
                "screenshot_path": os.path.abspath(self.config["screenshot_path"]),
                "logging": {"log_file": display_log_path(self.config)},
            },
        }

    def run_continuous(self):
        """Run continuous refresh loop with smart game detection and screensaver refresh"""
        # Notify systemd we're ready
        if SYSTEMD_AVAILABLE:
            daemon.notify("READY=1")
            logger.info("Watchdog enabled")

        # Start threads for both systemd and file-based heartbeats
        import threading

        # Systemd watchdog heartbeat
        if SYSTEMD_AVAILABLE:

            def systemd_heartbeat():
                while True:
                    daemon.notify("WATCHDOG=1")
                    time.sleep(30)  # Send heartbeat every 30 seconds

            systemd_thread = threading.Thread(target=systemd_heartbeat, daemon=True)
            systemd_thread.start()
            logger.info("Watchdog heartbeat started")

        # File-based heartbeat for enhanced watchdog
        def file_heartbeat():
            heartbeat_path = os.environ.get(
                "EINK_HEARTBEAT_PATH", "/tmp/eink_heartbeat"
            )
            while True:
                try:
                    # Publish the scheduler deadline atomically. A live heartbeat
                    # thread alone cannot extend a stalled scheduler's idle time.
                    temp = tempfile.NamedTemporaryFile(
                        mode="w", dir=os.path.dirname(heartbeat_path), delete=False
                    )
                    try:
                        with temp:
                            json.dump(self.heartbeat(), temp)
                        os.replace(temp.name, heartbeat_path)
                    finally:
                        Path(temp.name).unlink(missing_ok=True)
                    time.sleep(30)  # Update every 30 seconds
                except Exception as e:
                    logger.error(f"Heartbeat update failed - {e}")
                    time.sleep(30)

        file_thread = threading.Thread(target=file_heartbeat, daemon=True)
        file_thread.start()
        logger.info("File heartbeat started")

        try:
            return self.refresh_controller.run_continuous(self.wait_for_server)
        finally:
            self.cleanup()

    def cleanup(self):
        """Clean up resources."""
        logger.info("Cleaning up resources")
        if hasattr(self, "game_checker"):
            self.game_checker.cleanup()


def load_config(config_file=None):
    """Prefer an explicit path, then EINK_CONFIG_PATH, then the project file."""
    try:
        return CONFIG | read_runtime_config(config_file)
    except FileNotFoundError:
        if config_file or os.environ.get("EINK_CONFIG_PATH"):
            raise
        return CONFIG.copy()


def main():
    """Main entry point"""
    import argparse

    parser = argparse.ArgumentParser(description="E-Ink Scoreboard Display Controller")
    parser.add_argument(
        "--once", action="store_true", help="Update display once and exit"
    )
    parser.add_argument(
        "--force", action="store_true", help="Force update (bypass active game check)"
    )
    parser.add_argument(
        "--config", help="Override EINK_CONFIG_PATH or the project src/eink_config.json"
    )
    parser.add_argument("--interval", type=int, help="Refresh interval in seconds")
    parser.add_argument("--url", help="Web server URL")
    parser.add_argument(
        "--dithering", action="store_true", help="Apply e-ink dithering for testing"
    )

    args = parser.parse_args()

    # Load configuration
    try:
        config = load_config(args.config)
    except (OSError, ValueError, TypeError) as error:
        parser.error(f"Cannot load display configuration: {error}")

    # Setup comprehensive logging first
    setup_logging(config)

    # Override with command line arguments
    if args.interval:
        config["refresh_interval"] = args.interval
    if args.url:
        config["web_server_url"] = args.url
    if args.dithering:
        config["apply_dithering"] = True
        logger.info("Dithering enabled")

    # Create controller (test mode when using --once or --force)
    test_mode = args.once or args.force
    controller = EinkDisplayController(config, test_mode=test_mode)

    if args.once:
        try:
            if not controller.wait_for_server():
                sys.exit(1)
            mode = display_mode(urlsplit(config["web_server_url"]).query)
            success = controller.refresh_display(
                force_update=args.force or mode != "live"
            )
            sys.exit(0 if success else 1)
        finally:
            controller.cleanup()
    elif controller.run_continuous() is False:
        sys.exit(1)


if __name__ == "__main__":
    main()
