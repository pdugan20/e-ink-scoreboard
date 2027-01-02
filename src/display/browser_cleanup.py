"""
Enhanced browser cleanup and memory recovery for Pi Zero.
"""

import logging
import subprocess
import time

import psutil

logger = logging.getLogger(__name__)


class BrowserCleanup:
    """Only manage browser processes descended from this display process."""

    @staticmethod
    def browser_children():
        try:
            children = psutil.Process().children(recursive=True)
        except psutil.Error as error:
            logger.warning("Cannot inspect browser children: %s", error)
            return []
        browsers = []
        for proc in children:
            try:
                name = proc.name().lower()
                if any(
                    token in name for token in ("chrome", "chromium", "playwright")
                ) or (
                    "node" in name and "playwright" in " ".join(proc.cmdline()).lower()
                ):
                    browsers.append(proc)
            except psutil.Error:
                continue
        return browsers

    @staticmethod
    def stop_browser_children():
        """Terminate owned descendants, then stop only those that outlive the grace period."""
        children = BrowserCleanup.browser_children()
        for proc in children:
            try:
                proc.terminate()
            except psutil.Error:
                continue
        if children:
            time.sleep(1)
        for proc in children:
            try:
                if proc.is_running():
                    proc.kill()
            except psutil.Error:
                continue
        return len(children)

    @staticmethod
    def emergency_memory_recovery():
        """Emergency memory recovery when critically low."""
        try:
            BrowserCleanup.stop_browser_children()

            # Clear page cache
            try:
                subprocess.run(["sync"], timeout=5)
                with open("/proc/sys/vm/drop_caches", "w") as f:
                    f.write("1")  # Clear page cache
            except Exception:
                pass  # May not have permissions

            # Force garbage collection
            import gc

            gc.collect()

            # Check recovered memory
            mem = psutil.virtual_memory()
            available_mb = mem.available / 1024 / 1024
            logger.info(
                f"Emergency recovery complete. Available memory: {available_mb:.0f}MB"
            )

            return available_mb

        except Exception as e:
            logger.error(f"Emergency recovery failed: {e}")
            return 0

    @staticmethod
    def monitor_and_kill_timeout(pid, timeout_seconds=30):
        """Monitor a process and kill if it exceeds timeout."""
        try:
            proc = psutil.Process(pid)
            proc.wait(timeout=timeout_seconds)
        except psutil.TimeoutExpired:
            logger.warning(
                f"Process {pid} exceeded {timeout_seconds}s timeout, killing..."
            )
            try:
                proc.kill()
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                pass
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            pass  # Process already gone
