"""Check the Pi and developer dependency entry points and the real ditherer."""

import re
from pathlib import Path
from unittest.mock import Mock

import pytest
from packaging.requirements import Requirement
from PIL import Image

from src.display.display_worker import _apply_dithering

ROOT = Path(__file__).resolve().parents[2]


def read_packages(path, *, constraints=False):
    packages = []
    for line in (ROOT / path).read_text().splitlines():
        line = line.partition("#")[0].strip()
        if line.startswith(("-r ", "-c ")):
            if line.startswith("-c ") == constraints:
                packages.extend(read_packages(line[3:], constraints=False))
        elif line and not constraints:
            packages.append(Requirement(line))
    return packages


@pytest.mark.parametrize("version", ["3.11", "3.13"])
def test_pi_has_one_compatible_pin_per_runtime_dependency(version):
    environment = {
        "python_version": version,
        "sys_platform": "linux",
        "platform_machine": "aarch64",
    }
    runtime = read_packages("requirements.txt")
    dev = read_packages("requirements-dev.txt")
    pi_names = {p.name for p in runtime}
    dev_names = {p.name for p in dev}
    assert pi_names - dev_names == {"inky"}
    assert dev_names - pi_names == {"pre-commit", "ruff"}
    pins = [
        p
        for p in read_packages("requirements.txt", constraints=True)
        if not p.marker or p.marker.evaluate(environment)
    ]
    for package in runtime:
        if package.url:
            assert re.search(r"@[0-9a-f]{40}$", package.url)
            continue
        candidates = [
            p
            for p in pins + [package]
            if p.name.lower() == package.name.lower()
            and str(p.specifier).startswith("==")
        ]
        assert len(candidates) == 1, package.name
        assert next(iter(candidates[0].specifier)).version in package.specifier


def test_ditherer_reduces_a_frame_to_the_display_palette(caplog):
    image = Image.new("RGB", (35, 39), "#606060")
    panel = Mock()
    panel._palette_blend.return_value = [0x000000, 0xFFFFFF]
    with caplog.at_level("INFO"):
        output = _apply_dithering(image, panel, 0.8)
    assert output.size == image.size
    assert "Applied Bayer dithering" in caplog.text
    # Reference 8×8 tile from hitherdither's B(8) and threshold 64 at gray 96.
    # Compare even the partial tiles and the transition to the second strip.
    tile = ["01010101", "10101010"] * 3 + ["01010101", "11101010"]
    for y in range(image.height):
        for x in range(image.width):
            expected = 255 * int(tile[y % 8][x % 8])
            assert output.getpixel((x, y)) == (expected,) * 3
