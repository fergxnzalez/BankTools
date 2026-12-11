"""Creates BankTools.app on macOS, so BankTools opens like any Mac program
(Launchpad, Spotlight, Dock) instead of from a folder.

The .app is small: it only starts BankTools from this folder (with its .venv).
It goes in /Applications (or ~/Applications if /Applications is not writable).
Called by Install_Mac.command and, silently, every time BankTools starts on a Mac
(so it is also created after an update and fixed if the folder was moved).
"""
from __future__ import annotations

import plistlib
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
APP_NAME = "BankTools"
ICON_PNG = HERE / "assets" / "icon_1024.png"
LAUNCHER = """#!/bin/bash
# Starts BankTools from its folder. Errors are written to banktools_error.log in that folder.
APP_DIR={folder}
cd "$APP_DIR" || exit 1
if [ -x "$APP_DIR/.venv/bin/python" ]; then
  exec "$APP_DIR/.venv/bin/python" "$APP_DIR/BankTools.py" 2>>"$APP_DIR/banktools_error.log"
fi
exec /usr/bin/env python3 "$APP_DIR/BankTools.py" 2>>"$APP_DIR/banktools_error.log"
"""


def _quote(path: Path) -> str:
    return "'" + str(path).replace("'", "'\\''") + "'"


def _version() -> str:
    try:
        return (HERE / "VERSION").read_text(encoding="utf-8").strip()
    except OSError:
        return "1.0"


def target_folder() -> Path:
    apps = Path("/Applications")
    if apps.is_dir() and _writable(apps):
        return apps
    user_apps = Path.home() / "Applications"
    user_apps.mkdir(exist_ok=True)
    return user_apps


def _writable(folder: Path) -> bool:
    try:
        with tempfile.NamedTemporaryFile(dir=folder):
            return True
    except OSError:
        return False


def existing_app() -> Path | None:
    for folder in (Path("/Applications"), Path.home() / "Applications"):
        app = folder / f"{APP_NAME}.app"
        if app.exists():
            return app
    return None


def _make_icns(resources: Path) -> bool:
    """PNG -> .icns with the tools every Mac has (sips, iconutil)."""
    if not ICON_PNG.exists() or not shutil.which("sips") or not shutil.which("iconutil"):
        return False
    with tempfile.TemporaryDirectory() as tmp:
        iconset = Path(tmp) / f"{APP_NAME}.iconset"
        iconset.mkdir()
        for size in (16, 32, 128, 256, 512):
            for scale in (1, 2):
                px = size * scale
                name = f"icon_{size}x{size}{'@2x' if scale == 2 else ''}.png"
                r = subprocess.run(["sips", "-z", str(px), str(px), str(ICON_PNG), "--out", str(iconset / name)],
                                   capture_output=True)
                if r.returncode != 0:
                    return False
        r = subprocess.run(["iconutil", "-c", "icns", str(iconset), "-o", str(resources / f"{APP_NAME}.icns")],
                           capture_output=True)
        return r.returncode == 0


def is_current(app: Path) -> bool:
    """True if the .app already starts THIS folder with THIS version."""
    try:
        info = plistlib.loads((app / "Contents" / "Info.plist").read_bytes())
        launcher = (app / "Contents" / "MacOS" / APP_NAME).read_text(encoding="utf-8")
    except (OSError, ValueError):
        return False
    return info.get("CFBundleShortVersionString") == _version() and _quote(HERE) in launcher


def create(force: bool = False) -> Path:
    if sys.platform != "darwin":
        raise RuntimeError("BankTools.app can only be created on a Mac.")
    old = existing_app()
    if old and not force and is_current(old):
        return old
    destination = (old.parent if old else target_folder()) / f"{APP_NAME}.app"
    with tempfile.TemporaryDirectory() as tmp:
        app = Path(tmp) / f"{APP_NAME}.app"
        macos, resources = app / "Contents" / "MacOS", app / "Contents" / "Resources"
        macos.mkdir(parents=True)
        resources.mkdir()
        launcher = macos / APP_NAME
        launcher.write_text(LAUNCHER.format(folder=_quote(HERE)), encoding="utf-8")
        launcher.chmod(0o755)
        has_icon = _make_icns(resources)
        info = {
            "CFBundleName": APP_NAME, "CFBundleDisplayName": APP_NAME,
            "CFBundleIdentifier": "com.banktools.app", "CFBundleExecutable": APP_NAME,
            "CFBundlePackageType": "APPL", "CFBundleShortVersionString": _version(),
            "CFBundleVersion": _version(), "LSMinimumSystemVersion": "10.13",
            "NSHighResolutionCapable": True,
        }
        if has_icon:
            info["CFBundleIconFile"] = APP_NAME
        (app / "Contents" / "Info.plist").write_bytes(plistlib.dumps(info))
        if destination.exists():
            shutil.rmtree(destination)
        shutil.move(str(app), str(destination))
    lsregister = ("/System/Library/Frameworks/CoreServices.framework/Frameworks/LaunchServices.framework"
                  "/Support/lsregister")
    if Path(lsregister).exists():  # so Finder / Launchpad show the new icon right away
        subprocess.run([lsregister, "-f", str(destination)], capture_output=True)
    return destination


def ensure() -> None:
    """Silent version used at start-up: never stops BankTools if something fails."""
    try:
        if sys.platform == "darwin":
            create()
    except Exception:
        pass


if __name__ == "__main__":
    path = create(force=True)
    print(f"Created {path}. Open it from Launchpad, Spotlight or the Applications folder.")
