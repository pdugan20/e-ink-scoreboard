"""Run the interactive choices with a disposable project and home."""

import json
import os
import shutil
import subprocess

import pytest

from api.config_api import _parse_js_config


@pytest.fixture
def project(tmp_path):
    (tmp_path / "scripts").mkdir()
    shutil.copy("scripts/configure.sh", tmp_path / "scripts")
    shutil.copytree(
        "src",
        tmp_path / "src",
        ignore=shutil.ignore_patterns(".*", "__pycache__", "assets", "test-data"),
    )
    return tmp_path


def configure(project, choices):
    return subprocess.run(
        ["bash", "scripts/configure.sh"],
        input=choices,
        capture_output=True,
        text=True,
        cwd=project,
        env={"PATH": os.environ["PATH"], "HOME": str(project), "PYTHONNOUSERSITE": "1"},
        timeout=10,
    )


def test_setup_saves_padres_and_disables_both_screensaver_modes(project):
    result = configure(project, "9,31\n8\nEurope/London\n2\n2\n2\n3\n")
    assert result.returncode == 0, result.stderr
    frontend = _parse_js_config((project / "src/static/js/config.js").read_text())
    assert frontend["favorite_teams"] == ["Seattle Mariners", "San Diego Padres"]
    assert frontend["timezone"] == "Europe/London"
    assert frontend["theme"] == "team_colors"
    assert frontend["show_screensaver"] is False
    assert frontend["screensaver_mode"] == "off"
    backend = json.loads((project / "src/eink_config.json").read_text())
    assert backend["screensaver_mode"] == "off"
    assert backend["refresh_interval"] == 900


@pytest.mark.parametrize("choices", ["31\n", "2\n8\nAmerica/Seattle\n1\n1\n1\n3\n"])
def test_aborted_or_invalid_setup_preserves_both_files(project, choices):
    files = [
        project / "src" / name for name in ["eink_config.json", "static/js/config.js"]
    ]
    before = [file.read_bytes() for file in files]
    assert configure(project, choices).returncode != 0
    assert before == [file.read_bytes() for file in files]


def test_yes_keeps_an_existing_postgame_mode(project):
    backend = project / "src/eink_config.json"
    backend.write_text(
        json.dumps(
            {**json.loads(backend.read_text()), "screensaver_mode": "after_last_game"}
        )
    )
    frontend = project / "src/static/js/config.js"
    frontend.write_text(
        frontend.read_text().replace(
            "screensaverMode = SCREENSAVER_MODES.NO_GAMES",
            "screensaverMode = SCREENSAVER_MODES.AFTER_LAST_GAME",
        )
    )
    result = configure(project, "1\n1\n1\n1\n1\n3\n")
    assert result.returncode == 0
    assert (
        _parse_js_config(frontend.read_text())["screensaver_mode"] == "after_last_game"
    )
    assert json.loads(backend.read_text())["screensaver_mode"] == "after_last_game"


def test_project_environment_takes_priority_over_old_pi_install(project):
    import sys

    venv = project / "venv/bin"
    venv.mkdir(parents=True)
    (venv / "python").write_text(f'#!/bin/sh\nexec "{sys.executable}" "$@"\n')
    (venv / "python").chmod(0o755)
    old = project / ".virtualenvs/pimoroni/bin"
    old.mkdir(parents=True)
    (old / "python").symlink_to("/usr/bin/false")
    result = configure(project, "1\n1\n1\n1\n1\n3\n")
    assert result.returncode == 0
