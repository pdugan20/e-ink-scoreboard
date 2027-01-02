"""
Refresh logic and timing for e-ink display controller.
"""

import gc
import logging
import time
from datetime import datetime, timedelta

import psutil
import requests

from config.memory_config import MEMORY_STARTUP_WAIT_MB
from utils.logging_config import log_resource_snapshot

logger = logging.getLogger(__name__)


class RefreshController:
    """Handles the refresh timing and decision logic for e-ink display."""

    def __init__(self, config, game_checker, screenshot_controller):
        self.config = config
        self.idle_until = 0
        self.waiting_for_scores = False
        self.game_checker = game_checker
        self.screenshot_controller = screenshot_controller

    def _wait_for_memory_on_startup(self):
        """Wait for sufficient memory before attempting first display update"""

        max_wait_minutes = 5
        check_interval = 10  # seconds

        start_time = time.time()

        while time.time() - start_time < (max_wait_minutes * 60):
            try:
                mem = psutil.virtual_memory()
                available_mb = mem.available / 1024 / 1024

                if available_mb >= MEMORY_STARTUP_WAIT_MB:
                    logger.info(
                        f"Sufficient memory available for startup: {available_mb:.0f}MB"
                    )
                    return

                logger.info(
                    f"Waiting for memory to free up: {available_mb:.0f}MB available, need {MEMORY_STARTUP_WAIT_MB}MB"
                )

                gc.collect()

                time.sleep(check_interval)

            except Exception as e:
                logger.warning(f"Memory check error - {e}")
                return  # Proceed anyway if we can't check

        logger.warning(
            f"Memory wait timeout after {max_wait_minutes} minutes, proceeding anyway"
        )

    def refresh_display(self, force_update=False):
        """Complete refresh cycle: screenshot -> process -> display

        Display Update Logic:
        - force_update=True: Always updates display (used for new game days)
        - force_update=False: Only updates if there are active games running

        This prevents unnecessary e-ink refreshes when games are only scheduled
        but preserves the ability to update the display when games start.
        """
        logger.info("Starting display refresh")

        # Check for active games unless forced
        if not force_update:
            state = self.game_checker.get_game_state()
            if state.get("unavailable"):
                logger.warning("Scores unavailable, leaving the display unchanged")
                return False
            if not state["has_active_games"]:
                logger.info("No active games - skipping update")
                return True  # Return success but skip display update

        # Take screenshot with retries
        screenshot_success = False
        for attempt in range(self.config["max_retries"]):
            if self.screenshot_controller.take_screenshot():
                screenshot_success = True
                break
            else:
                if attempt < self.config["max_retries"] - 1:
                    logger.warning(
                        f"Screenshot attempt {attempt + 1} failed, retrying..."
                    )
                    time.sleep(self.config["retry_delay"])

        if not screenshot_success:
            logger.error("Failed to take screenshot after all retries")
            return False

        # Process image
        img = self.screenshot_controller.process_image()
        if not img:
            return False

        # Update display
        return self.screenshot_controller.update_display(img)

    def _sleep_until_tomorrow(self):
        """Sleep until the next day, in 5-minute chunks for signal responsiveness."""
        logger.info(
            "All games finished for today, display staying static until next day"
        )
        now = datetime.now()
        tomorrow = datetime(now.year, now.month, now.day) + timedelta(days=1)
        seconds_until_tomorrow = (tomorrow - now).total_seconds()
        sleep_seconds = seconds_until_tomorrow + 60
        logger.info(
            f"Sleeping for {sleep_seconds / 3600:.1f} hours until next day "
            f"({tomorrow.strftime('%Y-%m-%d %H:%M:%S')})"
        )
        # Sleep in 5-minute chunks so system can respond to signals.
        # Heartbeat is handled by the daemon thread in eink_display.py.
        chunk_seconds = 300
        remaining = sleep_seconds
        while remaining > 0:
            sleep_time = min(chunk_seconds, remaining)
            self.idle_until = time.time() + sleep_time + 180
            time.sleep(sleep_time)
            remaining -= sleep_time

    def run_continuous(self, wait_for_server_callback):
        """Run continuous refresh loop with smart game detection and screensaver refresh"""
        logger.info(
            f"Starting continuous refresh every {self.config['refresh_interval']} seconds"
        )

        if not wait_for_server_callback():
            return False

        # Wait for sufficient memory on startup
        self._wait_for_memory_on_startup()

        last_displayed = None
        last_feed_check = None
        feed_available = False
        mode = self.config.get("screensaver_mode", "no_games")

        while True:
            try:
                now = datetime.now()
                state = self.game_checker.get_game_state()
                self.waiting_for_scores = state.get("unavailable", False)
                if self.waiting_for_scores:
                    # Keep the previous panel contents. Never commit an outage as
                    # an empty schedule or start the postgame sleep on stale data.
                    interval = int(self.config["refresh_interval"])
                    self.idle_until = time.time() + interval + 180
                    time.sleep(interval)
                    continue
                active = state["has_active_games"]
                scheduled = state.get("scheduled_games", [])
                finals = state.get("final_games", [])
                all_final = (
                    bool(finals)
                    and not active
                    and not scheduled
                    and state.get("all_games_final", True)
                )
                can_show_feed = mode != "off" and (
                    not state["has_any_games"]
                    or (all_final and mode == "after_last_game")
                )

                # Rotate articles hourly. A day without an eligible feed is a
                # static board, but a temporary feed outage can recover later.
                hour = (now.date(), now.hour)
                if not can_show_feed:
                    last_feed_check = None
                    feed_available = False
                elif not feed_available or last_feed_check != hour:
                    feed_available = bool(
                        self.game_checker.check_screensaver_eligible()
                    )
                    last_feed_check = hour

                # Compare the actual slate, including start times and finals,
                # with what reached the panel. A failed write is never a match.
                snapshot = (
                    now.date(),
                    active,
                    scheduled,
                    finals,
                    hour if feed_available else None,
                )
                success = True
                if active or snapshot != last_displayed:
                    # The decision already used a single consistent game state.
                    success = self.refresh_display(force_update=True)
                    if success:
                        last_displayed = snapshot
                    else:
                        logger.error("Display refresh failed, will retry next check")

                if success and all_final and not can_show_feed:
                    self._sleep_until_tomorrow()
                    continue

                # Hourly maintenance: resource snapshot and garbage collection
                if now.minute == 0:
                    log_resource_snapshot(logger, "HOURLY_CHECK")
                    gc.collect()

                interval = int(self.config["refresh_interval"])
                if success and not active:
                    self.idle_until = time.time() + interval + 180
                else:
                    self.idle_until = 0
                time.sleep(interval)

            except KeyboardInterrupt:
                logger.info("Shutting down")
                break
            except (requests.exceptions.RequestException, TimeoutError) as e:
                logger.warning(f"Network error - {e}")
                log_resource_snapshot(logger, "NETWORK_ERROR")
                time.sleep(
                    min(self.config["retry_delay"] * 2, 30)
                )  # Backoff with max 30s
            except MemoryError as e:
                logger.critical(
                    f"Memory error detected - system may be low on RAM: {e}"
                )
                log_resource_snapshot(logger, "MEMORY_ERROR")
                gc.collect()
                time.sleep(
                    min(self.config["retry_delay"] * 5, 120)
                )  # Longer backoff for memory issues
            except Exception as e:
                logger.error(f"Refresh loop error - {e}")
                log_resource_snapshot(logger, "UNEXPECTED_ERROR")
                # Try to continue with a longer delay to prevent tight error loops
                time.sleep(min(self.config["retry_delay"] * 3, 60))  # Longer backoff
