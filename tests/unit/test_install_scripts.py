"""Run the Pi scripts on a disposable filesystem with no system command access."""

import json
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
    shutil.copy(ROOT / "requirements-browser.txt", tmp_path)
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
            env={
                "PATH": str(commands),
                "HOME": str(tmp_path),
                "TMPDIR": str(tmpdir),
                "GIT_CONFIG_NOSYSTEM": "1",
                "GIT_CONFIG_GLOBAL": "/dev/null",
                "LC_ALL": "C",
                "GIT_ALLOW_PROTOCOL": "file",
            },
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
    packages = next(
        line.split()
        for line in (tmp_path / "actions").read_text().splitlines()
        if "python3-pip" in line
    )
    assert {"build-essential", "python3-dev", "libopenblas-dev", "tzdata"} <= set(
        packages
    )
    assert "libatlas-base-dev" not in packages


@pytest.mark.parametrize("available", [True, False])
def test_verify_requires_usable_zoneinfo(pi, tmp_path, available):
    no_zones = "" if available else "export PYTHONTZPATH=''"
    executable(
        tmp_path / ".virtualenvs/pimoroni/bin/python",
        f"""
if [[ "$*" == *"zoneinfo"* ]]; then
    {no_zones}
    exec "{sys.executable}" -S "$@"
fi
""",
    )
    result = pi("verify-real.sh", "--quick")
    expected = "PASS" if available else "FAIL"
    assert f"[{expected}] Time zone data" in result.stdout
    if not available:
        assert result.returncode != 0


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


@pytest.fixture
def checkout(pi, tmp_path):
    """An installed branch and upstream in one offline test repository."""
    for path in ["src/config", "src/static/js"]:
        shutil.copytree(
            ROOT / path, tmp_path / path, ignore=shutil.ignore_patterns("__pycache__")
        )
    backend = tmp_path / "src/eink_config.json"
    frontend = tmp_path / "src/static/js/config.js"
    shutil.copy(ROOT / "src/eink_config.json", backend)
    executable(tmp_path / "bin/git", f'exec "{shutil.which("git")}" "$@"')
    executable(
        tmp_path / ".virtualenvs/pimoroni/bin/python",
        f'''if [[ "$1" == "-c" ]]; then exit 0; fi
if [[ "$1" == "-m" && ("$2" == "playwright" || "$2" == "pip") ]]; then
    tool=$2; shift 2; exec "$tool" "$@"
fi
exec "{sys.executable}" "$@"''',
    )

    def git(*args):
        return subprocess.check_output(
            [shutil.which("git"), *args],
            cwd=tmp_path,
            text=True,
            env={
                "HOME": str(tmp_path),
                "GIT_ALLOW_PROTOCOL": "file",
                "GIT_CONFIG_NOSYSTEM": "1",
            },
            stderr=subprocess.PIPE,
        ).strip()

    git("init", "-b", "main")
    git("config", "user.email", "test@example.invalid")
    git("config", "user.name", "Test")
    git("config", "merge.autoStash", "true")
    git("remote", "add", "origin", ".")
    git("add", "src")
    git("commit", "-m", "installed")
    git("branch", "installed")
    return git, backend, frontend


@pytest.mark.parametrize("failure", ["offline", "conflict", "staged", "invalid"])
def test_upgrade_failure_leaves_settings_and_index_alone(checkout, pi, failure):
    git, backend, frontend = checkout
    if failure == "offline":
        git("remote", "set-url", "origin", "./missing")
    elif failure == "invalid":
        frontend.write_text(frontend.read_text() + "\n{\n")
    else:
        frontend.write_text(
            frontend.read_text().replace("Seattle Mariners", "New York Mets")
        )
    git("commit", "--allow-empty", "-am", "next")
    git("switch", "installed")
    backend.write_text(
        json.dumps(dict(json.loads(backend.read_text()), refresh_interval=120))
    )
    frontend.write_text(
        frontend.read_text().replace("Seattle Mariners", "Boston Red Sox")
    )
    if failure == "staged":
        git("add", "src/eink_config.json")
    before = (
        backend.read_bytes(),
        frontend.read_bytes(),
        git("status", "--porcelain", "-uno"),
    )
    result = pi("upgrade.sh")
    assert result.returncode != 0, result.stdout
    assert (
        backend.read_bytes(),
        frontend.read_bytes(),
        git("status", "--porcelain", "-uno"),
    ) == before
    assert not git("stash", "list")
    assert git("rev-parse", "HEAD") == git("rev-parse", "main^")
    assert "[Step 2/5]" not in result.stdout


def test_upgrade_merges_independent_edits_without_touching_existing_stash(checkout, pi):
    git, backend, frontend = checkout
    frontend.write_text(frontend.read_text() + "\n// new default\n")
    backend.write_text(
        backend.read_text().replace('"display_height": 480', '"display_height": 600')
    )
    git("commit", "-am", "next")
    git("switch", "installed")
    frontend.write_text(frontend.read_text() + "\n// unrelated\n")
    git("stash", "push", "-m", "preexisting")
    previous = git("rev-parse", "stash")
    frontend.write_text(
        frontend.read_text().replace("Seattle Mariners", "Boston Red Sox")
    )
    backend.write_text(
        backend.read_text().replace(
            '"refresh_interval": 900', '"refresh_interval": 120'
        )
    )
    result = pi("upgrade.sh")
    assert result.returncode == 0, result.stdout + result.stderr
    assert "Boston Red Sox" in frontend.read_text()
    assert "// new default" in frontend.read_text()
    assert json.loads(backend.read_text())["refresh_interval"] == 120
    assert json.loads(backend.read_text())["display_height"] == 600
    assert git("rev-parse", "HEAD") == git("rev-parse", "main")
    assert git("rev-parse", "stash") == previous


def test_rejected_fast_forward_restores_live_edits(checkout, pi):
    git, backend, frontend = checkout
    other = frontend.with_name("settings-wifi.js")
    frontend.write_text(frontend.read_text() + "\n// new default\n")
    other.write_text("// changed remotely")
    git("commit", "-am", "next")
    git("switch", "installed")
    other.write_text("// changed locally")
    frontend.write_text(
        frontend.read_text().replace("Seattle Mariners", "Boston Red Sox")
    )
    backend.write_text(
        backend.read_text().replace(
            '"refresh_interval": 900', '"refresh_interval": 120'
        )
    )
    before = (backend.read_bytes(), frontend.read_bytes())
    result = pi("upgrade.sh")
    assert result.returncode != 0
    assert "would be overwritten by merge" in result.stderr
    assert other.read_text() == "// changed locally"
    assert (backend.read_bytes(), frontend.read_bytes()) == before
    assert not git("stash", "list")
    assert git("rev-parse", "HEAD") == git("rev-parse", "main^")


def test_check_merged_settings_against_incoming_display_modules(checkout, pi):
    git, backend, frontend = checkout
    other = frontend.with_name("theme-manager.js")
    other.write_text("import { NEW_THEME } from './config.js';\n" + other.read_text())
    git("commit", "-am", "next")
    git("switch", "installed")
    result = pi("upgrade.sh")
    assert result.returncode != 0
    assert git("rev-parse", "HEAD") == git("rev-parse", "main^")


def test_retry_after_checkout_advanced_but_publication_failed(checkout, pi, tmp_path):
    git, backend, frontend = checkout
    frontend.write_text(frontend.read_text() + "\n// new default\n")
    git("commit", "-am", "next")
    git("switch", "installed")
    frontend.write_text(
        frontend.read_text().replace("Seattle Mariners", "Boston Red Sox")
    )
    before = frontend.read_bytes()
    wrapper = tmp_path / "bin/git"
    original = wrapper.read_text()
    executable(
        wrapper, f'"{shutil.which("git")}" "$@"\nif [ "$1" = merge ]; then exit 2; fi'
    )
    assert pi("upgrade.sh").returncode != 0
    assert git("rev-parse", "HEAD") == git("rev-parse", "main")
    assert frontend.read_bytes() == before
    wrapper.write_text(original)
    result = pi("upgrade.sh")
    assert result.returncode == 0, result.stderr
    assert "Boston Red Sox" in frontend.read_text()
    assert "// new default" in frontend.read_text()
    assert not git("for-each-ref", "refs/scoreboard/upgrade-base")


def test_web_upgrade_verifies_before_restarting_and_leaves_server_to_api(
    checkout, pi, tmp_path
):
    git, backend, frontend = checkout
    git("commit", "--allow-empty", "-m", "next")
    git("switch", "installed")
    executable(
        tmp_path / "scripts/verify-installation.sh", 'echo verify >> "$HOME/actions"'
    )
    result = pi("upgrade.sh", "--web", git("rev-parse", "main"))
    assert result.returncode == 0, result.stderr
    actions = (tmp_path / "actions").read_text().splitlines()
    assert not any("tee " in line or "sudoers" in line for line in actions)
    assert "systemctl restart sports-server.service" not in actions
    assert actions.index("verify") < actions.index(
        "systemctl restart sports-watchdog.service"
    )
    # systemd propagates an explicit server restart to its display dependent.
    assert (
        "Requires=sports-server.service"
        in (ROOT / "services/sports-display.service").read_text()
    )


def test_web_upgrade_stops_if_main_changed_since_check(checkout, pi):
    git, _, _ = checkout
    git("commit", "--allow-empty", "-m", "next")
    git("switch", "installed")
    result = pi("upgrade.sh", "--web", "c" * 40)
    assert result.returncode != 0
    assert git("rev-parse", "HEAD") == git("rev-parse", "main^")


def test_service_file_changes_stop_web_update_before_checkout(checkout, pi, tmp_path):
    git, _, _ = checkout
    # Store just a test file upstream. No installed service file is touched.
    git("add", "services/sports-display.service")
    git("commit", "-m", "unit change")
    git("switch", "installed")
    result = pi("upgrade.sh", "--web", git("rev-parse", "main"))
    assert result.returncode == 13
    assert git("rev-parse", "HEAD") == git("rev-parse", "main^")
    assert not (tmp_path / "actions").exists()


def test_web_retry_checks_units_since_running_version_not_only_checkout(checkout, pi):
    git, _, _ = checkout
    git("add", "services/sports-display.service")
    git("commit", "-m", "unit change")
    result = pi(
        "upgrade.sh", "--web", git("rev-parse", "main"), git("rev-parse", "installed")
    )
    assert result.returncode == 13


def test_web_update_cannot_confirm_modified_application_code(checkout, pi, tmp_path):
    git, _, frontend = checkout
    git("commit", "--allow-empty", "-m", "next")
    git("switch", "installed")
    source = frontend.with_name("main.js")
    source.write_text("// local edit")
    result = pi("upgrade.sh", "--web", git("rev-parse", "main"))
    assert result.returncode == 14
    assert source.read_text() == "// local edit"
    assert git("rev-parse", "HEAD") == git("rev-parse", "main^")


@pytest.mark.parametrize("mode", ["install", "upgrade", "web", "failed", "changed"])
def test_uses_only_headless_shell_and_private_downloads(pi, tmp_path, mode):
    (tmp_path / "requirements-browser.txt").write_text("playwright==9.9.9\n")
    executable(
        tmp_path / ".virtualenvs/pimoroni/bin/python",
        """
if [[ "$1" == -m && "$2" == playwright ]]; then
    shift 2
    exec playwright "$@"
fi
if [[ "$1" == -m && "$2" == pip ]]; then
    shift 2
    exec pip "$@"
fi
if [[ "$*" == *"importlib.metadata"* ]]; then
    test ! -f "$HOME/changed"
elif [[ "$*" == *"chromium.launch"* ]]; then
    test -f "$HOME/installed"
fi
""",
    )
    executable(
        tmp_path / "bin/playwright",
        """
echo "$*|$TMPDIR" >> "$HOME/browser"
if [ "$1" = install ]; then
    test ! -f "$HOME/fail"
    test -d "$TMPDIR"
    echo ok > "$HOME/installed"
fi
""",
    )
    executable(tmp_path / "bin/pip", 'echo "$*" >> "$HOME/packages"')
    if mode in {"changed", "failed"}:
        (tmp_path / "changed").touch()
    if mode == "failed":
        (tmp_path / "fail").touch()
    args = {
        "install": ("install.sh", "--skip-update"),
        "upgrade": ("upgrade.sh",),
    }.get(mode, ("upgrade.sh", "--web", ""))
    result = pi(*args)
    calls = (tmp_path / "browser").read_text().splitlines()
    downloads = []
    for entry in calls:
        operation, work = entry.split("|")
        if operation == "install-deps chromium":
            assert mode in ("install", "upgrade")
            continue
        assert operation == "install --only-shell chromium"
        assert Path(work).is_relative_to(tmp_path) and not Path(work).exists()
        downloads.append(work)
    assert downloads and (tmp_path / "inky/untouched").exists()
    assert not list(tmp_path.glob(".scoreboard-browser.*"))
    packages = (tmp_path / "packages").read_text()
    if mode in {"changed", "failed"}:
        assert "--target" in packages
    if mode == "failed":
        assert result.returncode and "-r requirements.txt" not in packages
        assert "Upgrade complete" not in result.stdout
    else:
        assert result.returncode == 0, result.stderr
        assert (tmp_path / "installed").is_file()


@pytest.mark.parametrize("web", [True, False])
@pytest.mark.parametrize("missing", ["libatomic1", "tzdata"])
def test_missing_runtime_package_requires_local_upgrade(pi, tmp_path, web, missing):
    executable(
        tmp_path / "bin/dpkg-query",
        f'if [[ "$3" == "{missing}" ]]; then exit 1; fi; echo installed',
    )
    result = pi("upgrade.sh", *(("--web", "") if web else ()))
    if web:
        assert result.returncode == 15 and missing in result.stderr
        assert not (tmp_path / "actions").exists()
    else:
        assert result.returncode == 0, result.stderr
        assert f"apt-get install -y {missing}" in (tmp_path / "actions").read_text()
