"""Validate the settings module without running its contents."""

import shutil
import subprocess
import sys
from pathlib import Path


def check_frontend(source, *, root=Path(__file__).resolve().parents[2]):
    # Playwright bundles a recent Node even on a Pi without npm.
    import playwright

    bundled = Path(playwright.__file__).parent / "driver/node"
    node = bundled if bundled.is_file() else shutil.which("node")
    if not node:
        raise FileNotFoundError("Node runtime unavailable")
    checker = Path(__file__).with_name("check-frontend.mjs")
    subprocess.run(
        [node, "--experimental-vm-modules", checker, root],
        input=source,
        text=True,
        capture_output=True,
        check=True,
        timeout=10,
    )


if __name__ == "__main__":
    try:
        check_frontend(Path(sys.argv[1]).read_text())
    except subprocess.CalledProcessError:
        sys.exit("Display module syntax or imports are invalid")
    except (OSError, ImportError, subprocess.TimeoutExpired, ValueError) as error:
        sys.exit(f"Cannot verify config.js: {error}")
