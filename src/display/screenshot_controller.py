"""
Screenshot and image processing logic for e-ink display.
"""

import gc
import json
import logging
import os
import platform
import sys
import tempfile
import threading
from pathlib import Path

import psutil
from PIL import Image

from config.memory_config import (
    BROWSER_JS_HEAP_MB,
    MEMORY_MINIMUM_MB,
    MEMORY_RECOMMENDED_MB,
)
from display.browser_cleanup import BrowserCleanup
from utils.logging_config import (
    log_after_screenshot,
    log_before_screenshot,
)

logger = logging.getLogger(__name__)


class ScreenshotController:
    """Handles taking screenshots and processing images for e-ink display."""

    def __init__(self, config, test_mode=False):
        self.config = config
        self._capture = threading.local()
        self.test_mode = test_mode  # Skip resource checks in test mode
        self.is_mac = platform.system() == "Darwin"
        self.is_pi = platform.system() == "Linux" and self._is_raspberry_pi()

        if not self.is_pi:
            logger.info("Running in test mode (no physical eink display)")

    def _is_raspberry_pi(self):
        """Check if running on Raspberry Pi"""
        try:
            with open("/proc/cpuinfo") as f:
                cpuinfo = f.read()
                return "Raspberry Pi" in cpuinfo or "BCM" in cpuinfo
        except FileNotFoundError:
            return False

    def _check_memory_available(self):
        """Check if there's enough memory to safely take a screenshot."""
        try:
            mem = psutil.virtual_memory()
            available_mb = mem.available / 1024 / 1024

            if available_mb < MEMORY_RECOMMENDED_MB:
                logger.warning(
                    f"Low memory: {available_mb:.0f}MB available (minimum {MEMORY_RECOMMENDED_MB}MB recommended)"
                )

                gc.collect()

                # Check again after cleanup
                mem = psutil.virtual_memory()
                available_mb = mem.available / 1024 / 1024

                if available_mb < MEMORY_MINIMUM_MB:
                    logger.error(
                        f"Critically low memory after cleanup: {available_mb:.0f}MB (minimum {MEMORY_MINIMUM_MB}MB)"
                    )
                    # Try emergency recovery
                    logger.info("Attempting emergency memory recovery...")
                    recovered_mb = BrowserCleanup.emergency_memory_recovery()
                    if recovered_mb < MEMORY_MINIMUM_MB:
                        logger.error(
                            f"Still low memory after emergency recovery: {recovered_mb:.0f}MB"
                        )
                        return False
                    logger.info(
                        f"Memory recovered to {recovered_mb:.0f}MB, proceeding..."
                    )
                elif available_mb < MEMORY_RECOMMENDED_MB:
                    logger.warning(
                        f"Memory still below recommended after cleanup: {available_mb:.0f}MB, proceeding cautiously"
                    )

            logger.debug(f"Memory check passed: {available_mb:.0f}MB available")
            return True

        except Exception as e:
            logger.warning(f"Could not check memory: {e}")
            return True  # Proceed anyway if we can't check

    def take_screenshot(self):
        """Take screenshot using Playwright with browser process management."""
        # Check memory before attempting screenshot
        if not self._check_memory_available():
            logger.warning("Insufficient memory for screenshot, skipping this cycle")
            return False

        log_before_screenshot(logger)
        try:
            # Subprocess guardian now handles timeouts and resource checks
            success = self._screenshot_playwright()
            log_after_screenshot(logger, success)

            # Force garbage collection after screenshot to free memory
            gc.collect()

            return success

        except TimeoutError as e:
            logger.error(f"Screenshot timed out: {e}")
            log_after_screenshot(logger, False)
            return False
        except ImportError as e:
            logger.error(f"Playwright not available: {e}")
            logger.error(
                "Please install Playwright: pip install playwright && playwright install chromium"
            )
            log_after_screenshot(logger, False)
            return False
        except Exception as e:
            logger.error(f"Screenshot failed: {e}")
            log_after_screenshot(logger, False)
            return False

    def _screenshot_playwright(self):
        """Take screenshot using subprocess to prevent kernel hangs."""
        logger.debug("Starting screenshot subprocess...")

        # ONLY use subprocess - no fallback to prevent freezes
        return self._screenshot_subprocess()

    def _screenshot_subprocess(self):
        """Run screenshot in subprocess that can be killed if it hangs."""
        try:
            from .subprocess_guardian import run_safe_subprocess

            # The status path is shared by the service and manual previews.
            # Only publish a fully decoded frame, on the same filesystem.
            self._capture.image = None
            status = Path(self.config["screenshot_path"])
            with tempfile.TemporaryDirectory(dir=status.parent) as work:
                frame = Path(work) / "frame.png"
                # Prepare config for subprocess
                config_data = {
                    "web_server_url": self.config["web_server_url"],
                    "screenshot_path": str(frame),
                    "display_width": self.config["display_width"],
                    "display_height": self.config["display_height"],
                    "screenshot_scale": self.config.get("screenshot_scale", 1),
                    "browser_js_heap_mb": BROWSER_JS_HEAP_MB,
                }
                config_json = json.dumps(config_data)

                # Path to worker script
                worker_path = os.path.join(
                    os.path.dirname(__file__), "screenshot_worker.py"
                )

                # Run subprocess with guardian protection
                logger.info("Taking screenshot via guarded subprocess...")
                # Skip resource checks in test mode (--once or --force)
                success, _, stderr = run_safe_subprocess(
                    [sys.executable, worker_path, config_json],
                    timeout=150,  # Increased for slow Pi Zero
                    check_resources=not self.test_mode,  # Skip checks in test mode
                    critical_operation=True,  # Screenshots are critical
                )

                if not success:
                    logger.error("Subprocess failed: %s", stderr)
                    return False
                with frame.open("rb") as source:
                    image = Image.open(source)
                    image.load()
                frame.replace(status)
                self._capture.image = image
                return True

        except Exception as e:
            logger.error(f"Subprocess screenshot error: {e}")
            return False

    def process_image(self):
        """Process screenshot for eink display"""
        try:
            img = self._capture.image
            self._capture.image = None
            if img is None:
                return None

            # Resize if needed
            target_size = (self.config["display_width"], self.config["display_height"])
            if img.size != target_size:
                img = img.resize(target_size, Image.LANCZOS)
                logger.info(f"Resized image to {target_size}")

            # Convert to RGB if needed
            if img.mode != "RGB":
                img = img.convert("RGB")

            # Apply dev-mode dithering preview (Pi dithering happens in display_worker)
            if self.config.get("apply_dithering", False) and not self.is_pi:
                img = self._apply_dev_dithering(img)
                logger.info("Applied dev-mode e-ink dithering preview")

            return img
        except Exception as e:
            logger.error(f"Image processing failed: {e}")
            return None

    def _apply_dev_dithering(self, img):
        """Apply 6-color dithering preview for development (Mac).
        On Pi, dithering uses Inky's actual palette inside display_worker.py."""
        try:
            # Dev mode: use exact Inky 6-color palette
            inky_palette = [
                (0, 0, 0),  # Black
                (255, 255, 255),  # White
                (255, 0, 0),  # Red
                (0, 255, 0),  # Green
                (0, 0, 255),  # Blue
                (255, 255, 0),  # Yellow
            ]

            # Create palette image for quantization
            palette_img = Image.new("P", (1, 1))
            palette_data = []
            for color in inky_palette:
                palette_data.extend(color)
            palette_data.extend([0] * (768 - len(palette_data)))  # Pad to 768
            palette_img.putpalette(palette_data)

            dithered = img.quantize(
                palette=palette_img, dither=Image.Dither.FLOYDSTEINBERG
            )
            logger.info("Applied Inky 6-color dithering (dev mode)")

            # Convert back to RGB for consistent handling
            return dithered.convert("RGB")

        except Exception as e:
            logger.warning(f"Dithering failed, using original image: {e}")
            return img

    def update_display(self, img):
        """Update the eink display or save for testing"""
        if self.is_pi:
            return self._update_display_subprocess(img)
        else:
            # Save for testing on Mac
            test_path = "test_display_output.png"
            img.save(test_path)
            logger.info(f"Test mode: saved display image to {test_path}")
            return True

    def _update_display_subprocess(self, img):
        """Run display update in subprocess that can be killed if SPI hangs."""
        try:
            from .subprocess_guardian import run_safe_subprocess

            with tempfile.NamedTemporaryFile(suffix=".png") as frame:
                img.save(frame, format="PNG")
                frame.flush()
                config_data = {
                    "screenshot_path": frame.name,
                    "apply_dithering": self.config.get("apply_dithering", False),
                    "dither_saturation": self.config.get("dither_saturation", 0.8),
                }
                config_json = json.dumps(config_data)

                worker_path = os.path.join(
                    os.path.dirname(__file__), "display_worker.py"
                )

                logger.info("Updating display via guarded subprocess...")
                success, _, stderr = run_safe_subprocess(
                    [sys.executable, worker_path, config_json],
                    timeout=90,
                    check_resources=False,  # Already checked during screenshot
                    critical_operation=True,
                )

            if success:
                logger.info("Display update subprocess succeeded")
                return True
            else:
                logger.error(f"Display update subprocess failed: {stderr}")
                return False

        except Exception as e:
            logger.error(f"Display update subprocess error: {e}")
            return False
