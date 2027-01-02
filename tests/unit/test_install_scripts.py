"""Run the Pi scripts on a disposable filesystem with no system command access."""

import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


def executable(path, script):
    path.parent.mkdir(exist_ok=True, parents=True)
    path.write_text(f"#!/bin/bash\nset -eu\n{script}\n")
    path.chmod(0o700)


@pytest.fixture
def pi(tmp_path):
    commands = tmp_path / "bin"
    commands.mkdir()
    for name in "awk cat chmod cmp dirname grep head mkdir mktemp sed tail".split():
        (commands / name).symlink_to(shutil.which(name))
    executable(
        commands / "sudo",
        'echo "$*" >> "$HOME/actions"\nif [ "$1" = tee ]; then cat >/dev/null; fi',
    )
    executable(commands / "systemctl", 'echo "$*" >> "$HOME/actions"')
    executable(
        commands / "crontab",
        'if [ "$1" = -l ]; then cat "$HOME/cron"; else cat > "$HOME/new"; cat "$HOME/new" > "$HOME/cron"; fi',
    )
    executable(commands / "git", 'if [ "$1" = clone ]; then exit 1; fi')
    executable(commands / "hostname", "echo scoreboard")
    executable(commands / "whoami", "echo scoreboard")
    executable(
        commands / "rm",
        f"""
for name in "$@"; do
    case "$name" in
        -*) ;;
        "$HOME"/*) {shutil.which("rm")} -rf -- "$name" ;;
        *) exit 3 ;;
    esac
done
""",
    )
    for name in ["pip", "playwright"]:
        executable(commands / name, "exit 0")
    venv = tmp_path / ".virtualenvs/pimoroni/bin"
    executable(venv / "python", 'if [[ "$*" == *"import inky"* ]]; then exit 1; fi')
    (venv / "activate").touch()
    (tmp_path / "cron").touch()
    (tmp_path / "cpuinfo").write_text("Raspberry Pi")
    (tmp_path / "inky").mkdir()
    (tmp_path / "inky/untouched").write_text("local edits")
    shutil.copytree(ROOT / "services", tmp_path / "services")
    scripts = tmp_path / "scripts"
    scripts.mkdir()
    for source in (ROOT / "scripts").glob("*.sh"):
        content = source.read_text().replace("/proc/cpuinfo", str(tmp_path / "cpuinfo"))
        for base in [
            "/etc",
            "/var/log",
            "/tmp/eink-logs",
            "/boot",
            "/dev/spidev",
            "/dev/i2c",
        ]:
            content = content.replace(base, str(tmp_path) + base)
        (scripts / source.name).write_text(content)
    (scripts / "verify-installation.sh").rename(scripts / "verify-real.sh")
    executable(scripts / "verify-installation.sh", "exit 0")

    def run(script, *args, cwd=tmp_path, tmpdir=tmp_path):
        return subprocess.run(
            ["/bin/bash", scripts / script, *args],
            cwd=cwd,
            env={"PATH": str(commands), "HOME": str(tmp_path), "TMPDIR": str(tmpdir)},
            capture_output=True,
            text=True,
            timeout=10,
        )

    return run


@pytest.mark.parametrize("script", ["install.sh", "uninstall.sh"])
def test_existing_inky_checkout_survives(pi, tmp_path, script):
    result = pi(script, "--all" if script == "uninstall.sh" else "--skip-update")
    if script == "install.sh":
        assert "Failed to clone" in result.stdout, result.stderr
        assert result.returncode != 0
    else:
        assert result.returncode == 0, result.stderr
    assert (tmp_path / "inky/untouched").read_text() == "local edits"


def test_remove_just_the_managed_reboot_pair(pi, tmp_path):
    cron = tmp_path / "cron"
    other = "# E-Ink Scoreboard log cleanup\n0 23 1 * * /sbin/shutdown -r now\n"
    cron.write_text(other)
    for _ in range(2):
        setup = pi("setup-services.sh")
        assert setup.returncode == 0, setup.stderr
    assert cron.read_text().count("0 4 * * * /sbin/shutdown -r now") == 1
    cron.write_text(cron.read_text() + "0 4 * * * /sbin/shutdown -r now\n")
    result = pi("uninstall.sh")
    assert result.returncode == 0, result.stderr
    assert cron.read_text() == other + "0 4 * * * /sbin/shutdown -r now\n"


def test_uninstall_removes_timer_and_own_advertisement(pi, tmp_path):
    units = tmp_path / "etc/systemd/system"
    units.mkdir(parents=True)
    names = ["scoreboard-update-check.timer", "scoreboard-update-check.service"]
    for unit in names:
        (units / unit).touch()
    ad = tmp_path / "etc/avahi/services/scoreboard.service"
    ad.parent.mkdir(parents=True)
    shutil.copyfile(ROOT / "services/scoreboard-avahi.service", ad)
    result = pi("uninstall.sh")
    assert result.returncode == 0, result.stderr
    actions = (tmp_path / "actions").read_text().splitlines()
    for unit in names:
        assert f"systemctl stop {unit}" in actions
        assert f"rm {units / unit}" in actions
    assert "systemctl disable scoreboard-update-check.timer" in actions
    assert f"rm {ad}" in actions
    ad.write_text("other service")
    (tmp_path / "actions").write_text("")
    assert pi("uninstall.sh").returncode == 0
    assert f"rm {ad}" not in (tmp_path / "actions").read_text()


def test_installer_cleans_private_checkout_from_another_directory(pi, tmp_path):
    cwd = tmp_path / "elsewhere"
    (cwd / "temp").mkdir(parents=True)
    executable(
        tmp_path / "bin/git",
        'echo "#!/bin/bash" > "$3/install.sh"; chmod +x "$3/install.sh"',
    )
    result = pi("install.sh", "--skip-update", cwd=cwd, tmpdir="temp")
    assert "Inky library installed" in result.stdout, result.stderr
    assert result.returncode == 0, result.stderr
    assert not list((cwd / "temp").iterdir())


@pytest.mark.parametrize("script", ["install.sh", "upgrade.sh"])
def test_verification_failure_stops_setup(pi, tmp_path, script):
    executable(
        tmp_path / "scripts/verify-installation.sh", 'echo "fatal verification"; exit 1'
    )
    executable(tmp_path / ".virtualenvs/pimoroni/bin/python", "exit 0")
    result = pi(script, "--skip-update")
    assert "fatal verification" in result.stdout, result.stderr
    assert result.returncode != 0
    assert "Upgrade complete" not in result.stdout
    assert "Next steps" not in result.stdout


@pytest.mark.parametrize(
    ("change", "valid"),
    [
        ("{", False),
        ("<<<<<<< local\n=======\n>>>>>>> main", False),
        ("missing export", False),
        ("commented export", False),
        ("missing theme", False),
        ("throw new Error();", True),
        ("", True),
    ],
)
def test_verify_checks_module_syntax_and_exports_without_system_node(
    pi, tmp_path, change, valid
):
    for path in (
        "dev_server.py",
        "eink_display.py",
        "display.html",
        "api/scores_api.py",
        "display/screenshot_controller.py",
        "display/game_checker.py",
        "watchdog_monitor.py",
        "eink_config.json",
    ):
        target = tmp_path / "src" / path
        target.parent.mkdir(exist_ok=True, parents=True)
        target.write_text("{}")
    (tmp_path / "dev").mkdir()
    (tmp_path / "dev/spidev0.0").touch()
    shutil.copytree(ROOT / "src/config", tmp_path / "src/config")
    executable(
        tmp_path / ".virtualenvs/pimoroni/bin/python",
        f'if [[ "$1" != -c ]]; then exec "{sys.executable}" "$@"; fi',
    )
    config = tmp_path / "src/static/js/config.js"
    shutil.copytree(ROOT / "src/static/js", config.parent)
    source = (ROOT / "src/static/js/config.js").read_text()
    if change == "missing export":
        source = source.replace("export const favoriteTeams", "const favoriteTeams")
    elif change == "missing theme":
        source = source.replace("export const THEMES", "const THEMES")
    elif change == "commented export":
        source = source.replace(
            "export const favoriteTeams", "/*\nexport const favoriteTeams"
        ).replace("// Timezone constants", "*/")
    else:
        source += change
    config.write_text(source)
    result = pi("verify-real.sh", "--quick")
    assert (result.returncode == 0) == valid, result.stdout + result.stderr
    if not valid:
        assert "[FAIL] config.js" in result.stdout
