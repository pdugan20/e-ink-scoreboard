"""Offline import, verification and rollback for a scoreboard settings file."""

import argparse
import json
import os
import shutil
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory, mkdtemp

from api import config_api as config
from config.check_frontend import check_frontend
from config.settings_store import _replace, _sync_directory, settings_transaction


def _projection(document):
    values = config.display_preferences(document)
    if values is None:
        raise ValueError("Expected an imported scoreboard settings file")
    module = config._render_js_config(values)
    check_frontend(module)
    return module


def _legacy():
    doc = config.read_eink_config()
    if config.display_preferences(doc) is not None:
        raise ValueError("Select the original settings pair before import or restore")
    return doc


def import_pair(destination):
    """Create a new, private state file without modifying the original pair."""
    destination = Path(destination).expanduser().absolute()
    if destination.resolve().is_relative_to(Path(__file__).resolve().parents[2]):
        raise ValueError("Choose a settings file outside the scoreboard checkout")
    if destination.exists() or destination.is_symlink():
        raise FileExistsError(destination)
    with settings_transaction(config.EINK_CONFIG_PATH, config.JS_CONFIG_PATH):
        legacy = _legacy()
        source = Path(config.JS_CONFIG_PATH).read_text()
        frontend = config._parse_js_config(source)
        if (
            not config.FRONTEND_FIELDS <= frontend.keys()
            or "mlb" not in config.parse_favorites(source)
            or config.validate_config(frontend)
            or legacy.get("screensaver_mode") != frontend["screensaver_mode"]
        ):
            raise ValueError("Original settings are incomplete or disagree")
        check_frontend(source)
        state = config.settings_document(legacy, frontend)
        if config._parse_js_config(_projection(state)) != frontend:
            raise ValueError("Imported settings differ from the original display")

        destination.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with TemporaryDirectory(dir=destination.parent) as staging:
            staged = Path(staging) / "settings.json"
            _replace(staged, state)
            # Publish only if the path is still unused, even for racing imports.
            os.link(staged, destination)
            _sync_directory(destination.parent)


def verify_file(path):
    with settings_transaction(path, config.JS_CONFIG_PATH):
        _projection(json.loads(Path(path).read_text()))


def restore_pair(path):
    """Bring post-import edits back to the original pair before switching back."""
    path = Path(path).expanduser().resolve()
    backend, frontend = Path(config.EINK_CONFIG_PATH), Path(config.JS_CONFIG_PATH)
    with settings_transaction(backend, frontend, related=[path]) as publish:
        legacy = _legacy()
        state = json.loads(path.read_text())
        module = _projection(state)
        del state[config.DISPLAY_KEY]
        backup = Path(mkdtemp(dir=path.parent, prefix="before-restore-"))
        shutil.copyfile(backend, backup / "eink_config.json")
        shutil.copyfile(frontend, backup / "config.js")
        publish(eink=legacy | state, js=module)
    return backup


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["import", "verify", "restore"])
    parser.add_argument("file", type=Path)
    args = parser.parse_args()
    path = args.file.expanduser()
    try:
        if args.action == "import":
            import_pair(path)
            print("Imported settings. Both original files are unchanged.")
        elif args.action == "verify":
            verify_file(path)
            print("Settings file and display module verified.")
        else:
            backup = restore_pair(path)
            print(f"Restored both settings files. Previous pair saved in {backup}")
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        parser.exit(1, f"Could not {args.action} settings: {error}\n")


if __name__ == "__main__":
    main()
