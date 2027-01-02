# Keep scoreboard settings outside Git

This is optional. Without an import, the scoreboard continues to use
`src/eink_config.json` and `src/static/js/config.js`. A plain JSON override
in `EINK_CONFIG_PATH` still uses the JavaScript file for display preferences.

An imported file holds the scheduler, feed and editable display settings.
The web server uses the tracked JavaScript as a template and serves the
display module at its existing URL. Saves update only the external file.
Import leaves both original files in place, including any earlier local edits.
It does not switch the running services.

## Prepare and compare

Use the service account on the Pi, in the project root. Keep the current
`EINK_CONFIG_PATH` if you already use a JSON override. Record that path
for rollback. Use an unused destination outside the checkout.

```bash
source "$HOME/.virtualenvs/pimoroni/bin/activate"
export PYTHONPATH=src
state=/var/lib/e-ink-scoreboard/settings.json
sudo install -d -m 0700 -o "$(id -un)" -g "$(id -gn)" "$(dirname "$state")"
sudo systemctl stop sports-watchdog sports-display sports-server
python -m config.settings_file import "$state"
python -m config.settings_file verify "$state"
```

The importer checks for missing fields, conflicting screensaver choices
and a changed display projection. It refuses to overwrite an existing file.
If either command fails, leave the service configuration alone, start the
original services and resolve the reported problem before switching.

## Switch all three services together

Install the [same drop-in](../services/scoreboard-settings.conf) for the web
server, display worker and watchdog. Check for existing overrides first.
If another drop-in sets a different path, reconcile it before continuing.

```bash
for unit in sports-server sports-display sports-watchdog; do
  sudo install -D -m 0644 services/scoreboard-settings.conf \
    "/etc/systemd/system/$unit.service.d/50-scoreboard-settings.conf"
done
sudo systemctl daemon-reload
export EINK_CONFIG_PATH="$state"
bash scripts/verify-installation.sh --quick
```

If verification passes, start the services. Use the same environment variable
in any new shell that runs configuration, diagnostic or local upgrade commands.

```bash
sudo systemctl start sports-server sports-display sports-watchdog
systemctl is-active sports-server sports-display sports-watchdog
```

Check the favorite teams, time zone, theme and screensaver in `/settings`.
Compare the next panel refresh with `/display`. If they disagree, stop and
check all three service overrides before editing anything else.

## Roll back and keep subsequent edits

Stop the three services first. Keep the new software installed until restore
finishes. For an original JSON override, set `EINK_CONFIG_PATH` to that old
path instead of unsetting it. Use the same shell setup and `state` as above.

```bash
sudo systemctl stop sports-watchdog sports-display sports-server
unset EINK_CONFIG_PATH
python -m config.settings_file restore "$state"
```

Restore saves a private backup of the previous pair next to the state file
and writes the current preferences back to both original files. The imported
file stays intact. If restore fails, keep the drop-ins and the imported file.
Only after a successful restore, disable the three drop-ins and check the
original configuration before starting the services.

```bash
for unit in sports-server sports-display sports-watchdog; do
  file="/etc/systemd/system/$unit.service.d/50-scoreboard-settings.conf"
  sudo mv -i "$file" "$file.disabled"
done
sudo systemctl daemon-reload
bash scripts/verify-installation.sh --quick &&
  sudo systemctl start sports-server sports-display sports-watchdog
```

Checked January 2, 2027 against Debian's
[systemd state directories](https://manpages.debian.org/bookworm/systemd/systemd.exec.5.en.html)
and [unit drop-ins](https://manpages.debian.org/bookworm/systemd/systemd.unit.5.en.html).
