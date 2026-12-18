"""Updates of BankTools.

Normal way: the new versions are published as GitHub Releases of the public repository
REPO (only program code - no data of any client). BankTools asks GitHub for the latest
release; if it is newer, "Update now" downloads its ZIP, checks its SHA-256 and installs it.
Without Internet, the same ZIP can be installed by hand (Settings > Install update from ZIP).

Installing a ZIP:
  1. checks it is a BankTools package and reads its version,
  2. copies the current version to backups/<version>_<date>/ (to go back if needed),
  3. replaces the program files,
  4. keeps everything that belongs to this computer: .venv (installed libraries), output, cache,
     input, backups and allowed_words.txt,
  5. installs libraries again ONLY if requirements*.txt changed (that step needs Internet).
"""
from __future__ import annotations

import datetime as dt
import os
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path, PurePosixPath

HERE = Path(__file__).resolve().parent
VERSION_FILE = HERE / "VERSION"
# Never replaced or deleted by an update: they belong to this computer / this user
KEEP = {".venv", "output", "cache", "input", "backups", "allowed_words.txt", "__pycache__",
        "claude_api_key.txt", "claude_model.txt", "claude_level.txt", "custom_readers", "ai_requests",
        "fx_rates", ".dnd_install_tried", "banktools_error.log", "filter_groups.json",
        "banks_status.json", "app_changes", ".git",
        "library", "library_location.txt", "library_off.txt", "output_mode.txt",
        "interface_tk.txt", ".web_install_tried", ".ocr_install_tried"}
REQUIREMENTS = ("requirements.txt", "requirements-pdf.txt", "requirements-extra.txt")


def current_version(folder: Path = HERE) -> str:
    try:
        return (folder / "VERSION").read_text(encoding="utf-8").strip() or "0"
    except OSError:
        return "0"


def version_tuple(version: str) -> tuple:
    parts = []
    for p in version.strip().split("."):
        digits = "".join(c for c in p if c.isdigit())
        parts.append(int(digits) if digits else 0)
    return tuple(parts)


def inspect_update(zip_path) -> tuple[str, str]:
    """Checks the ZIP and returns (version, folder prefix inside the ZIP)."""
    zip_path = Path(zip_path)
    if not zipfile.is_zipfile(zip_path):
        raise ValueError("This file is not a ZIP file.")
    with zipfile.ZipFile(zip_path) as z:
        names = [n for n in z.namelist() if not n.startswith("__MACOSX/")]
        main = [n for n in names if PurePosixPath(n).name == "BankTools.py"]
        if not main:
            raise ValueError("This ZIP is not a BankTools package (BankTools.py not found).")
        prefix = str(PurePosixPath(min(main, key=len)).parent)
        prefix = "" if prefix == "." else prefix + "/"
        for n in names:
            p = PurePosixPath(n)
            if p.is_absolute() or ".." in p.parts or "\\" in n:
                raise ValueError(f"Unsafe path inside the ZIP: {n}")
        if prefix + "VERSION" not in names:
            raise ValueError("This BankTools package has no VERSION file.")
        version = z.read(prefix + "VERSION").decode("utf-8").strip()
        if not version:
            raise ValueError("The VERSION file in the ZIP is empty.")
    return version, prefix


def _program_entries(folder: Path):
    return [p for p in folder.iterdir() if p.name not in KEEP]


def install_update(zip_path, folder: Path = HERE, log=print, run_pip=True) -> str:
    """Installs the ZIP over 'folder'. Returns the new version."""
    folder = Path(folder)
    version, prefix = inspect_update(zip_path)
    old_version = current_version(folder)
    old_requirements = {r: (folder / r).read_text(encoding="utf-8") if (folder / r).exists() else ""
                        for r in REQUIREMENTS}

    # 1) Backup of the current program files
    stamp = dt.datetime.now().strftime("%Y%m%d_%H%M%S")
    backup = folder / "backups" / f"{old_version}_{stamp}"
    backup.mkdir(parents=True)
    for entry in _program_entries(folder):
        target = backup / entry.name
        if entry.is_dir():
            shutil.copytree(entry, target, ignore=shutil.ignore_patterns("__pycache__"))
        else:
            shutil.copy2(entry, target)
    log(f"Backup of version {old_version} saved in backups/{backup.name}")

    # 2) Extract the new version to a temporary folder first (nothing is touched if this fails)
    staging = folder / "backups" / f"_new_{stamp}"
    staging.mkdir()
    try:
        with zipfile.ZipFile(zip_path) as z:
            for info in z.infolist():
                name = info.filename
                if not name.startswith(prefix) or name.startswith("__MACOSX/") or info.is_dir():
                    continue
                rel = PurePosixPath(name[len(prefix):])
                if not rel.parts or rel.parts[0] in KEEP:
                    continue
                target = staging.joinpath(*rel.parts)
                target.parent.mkdir(parents=True, exist_ok=True)
                with z.open(info) as src, open(target, "wb") as dst:
                    shutil.copyfileobj(src, dst)
                mode = (info.external_attr >> 16) & 0o777
                if mode & 0o111:
                    target.chmod(target.stat().st_mode | 0o111)  # keep .command files executable

        # 3) Replace: remove old program files, move the new ones in
        for entry in _program_entries(folder):
            shutil.rmtree(entry) if entry.is_dir() else entry.unlink()
        for entry in staging.iterdir():
            shutil.move(str(entry), str(folder / entry.name))
    except Exception:
        log("Problem while installing: restoring the previous version...")
        for entry in _program_entries(folder):
            shutil.rmtree(entry, ignore_errors=True) if entry.is_dir() else entry.unlink(missing_ok=True)
        for entry in backup.iterdir():
            (shutil.copytree if entry.is_dir() else shutil.copy2)(entry, folder / entry.name)
        raise
    finally:
        shutil.rmtree(staging, ignore_errors=True)
    if not (folder / "allowed_words.txt").exists():
        try:
            with zipfile.ZipFile(zip_path) as z:
                (folder / "allowed_words.txt").write_bytes(z.read(prefix + "allowed_words.txt"))
        except KeyError:
            pass
    log(f"Program files updated: {old_version} -> {version}")

    # 4) Libraries, only if they changed
    changed = [r for r in REQUIREMENTS if (folder / r).exists()
               and (folder / r).read_text(encoding="utf-8") != old_requirements[r]]
    if changed:
        venv_python = folder / ".venv" / ("Scripts/python.exe" if sys.platform.startswith("win") else "bin/python")
        if not run_pip:
            log("Libraries changed (not installed in this test run).")
        elif venv_python.exists():
            for r in changed:
                log(f"Libraries changed ({r}): installing, this needs Internet...")
                extra = ["--only-binary=cryptography"] if r == "requirements-pdf.txt" else []
                result = subprocess.run([str(venv_python), "-m", "pip", "install", "--disable-pip-version-check",
                                         "--prefer-binary", *extra, "-r", str(folder / r)],
                                        capture_output=True, text=True)
                if result.returncode != 0:
                    log(f"WARNING: could not install the libraries of {r}. Connect to the Internet and "
                        f"run the installer again (Install_Windows.bat / Install_Mac.command).\n"
                        + result.stdout[-800:] + result.stderr[-800:])
                else:
                    log("Libraries installed.")
        else:
            log("WARNING: the libraries changed but this copy has no .venv. Run the installer "
                "(Install_Windows.bat / Install_Mac.command) once.")
    else:
        log("Libraries unchanged: nothing to install.")
    return version


# ------------------------------------------------------------------ GitHub Releases

REPO = "fergxnzalez/BankTools"
API_LATEST = f"https://api.github.com/repos/{REPO}/releases/latest"
RELEASES_PAGE = f"https://github.com/{REPO}/releases"


class UpdateError(Exception):
    pass


def _get(url: str, timeout: int = 15, accept: str = "application/vnd.github+json") -> bytes:
    import urllib.error
    import urllib.request
    from net import ssl_context
    req = urllib.request.Request(url, headers={"Accept": accept, "User-Agent": "BankTools-updater"})
    try:
        with urllib.request.urlopen(req, timeout=timeout, context=ssl_context()) as r:
            return r.read()
    except urllib.error.HTTPError as e:
        raise UpdateError(f"GitHub answered {e.code} ({e.reason}).") from None
    except OSError as e:
        raise UpdateError(f"No connection to GitHub ({e}). Check the Internet connection.") from None


def latest_release(fetch=_get) -> dict:
    """{'version', 'zip_url', 'zip_name', 'sha256_url', 'notes', 'page'} of the latest release."""
    import json
    try:
        data = json.loads(fetch(API_LATEST))
    except ValueError:
        raise UpdateError("GitHub sent an unexpected answer.") from None
    version = str(data.get("tag_name", "")).lstrip("vV")
    assets = {a.get("name", ""): a.get("browser_download_url", "") for a in data.get("assets", [])}
    zip_name = next((n for n in assets if n.lower().endswith(".zip")), "")
    if not version or not zip_name:
        raise UpdateError("The latest release has no BankTools ZIP.")
    return {"version": version, "zip_url": assets[zip_name], "zip_name": zip_name,
            "sha256_url": assets.get(zip_name + ".sha256", ""), "notes": (data.get("body") or "").strip(),
            "page": data.get("html_url") or RELEASES_PAGE}


def update_available(fetch=_get, folder: Path = HERE):
    """The latest release if it is newer than the installed version, else None."""
    release = latest_release(fetch)
    return release if version_tuple(release["version"]) > version_tuple(current_version(folder)) else None


def download_release(release: dict, folder: Path = HERE, fetch=_get) -> Path:
    """Downloads the release ZIP to backups/downloads/ and checks it (SHA-256 + BankTools package)."""
    import hashlib
    target_dir = folder / "backups" / "downloads"
    target_dir.mkdir(parents=True, exist_ok=True)
    data = fetch(release["zip_url"], timeout=300, accept="application/octet-stream")
    if release.get("sha256_url"):
        expected = fetch(release["sha256_url"], accept="application/octet-stream").decode("utf-8", "replace").split()
        if not expected or hashlib.sha256(data).hexdigest() != expected[0].lower():
            raise UpdateError("The downloaded file is damaged (SHA-256 does not match). Nothing was installed. "
                              "Try again.")
    target = target_dir / Path(release["zip_name"]).name
    target.write_bytes(data)
    version, _ = inspect_update(target)
    if version_tuple(version) != version_tuple(release["version"]):
        raise UpdateError(f"The downloaded ZIP is version {version}, not {release['version']}.")
    return target


def restart():
    """Starts the program again (new version) and ends this process.

    Works from any thread: sys.exit() in a thread only ends that thread (the old window stayed open
    and Python had to be force quit), so the process is ended with os._exit(). The new process is
    detached so that ending this one never takes it along."""
    script = str(HERE / "BankTools.py")
    exe = sys.executable
    if sys.platform.startswith("win") and exe.lower().endswith("python.exe"):
        pythonw = Path(exe).with_name("pythonw.exe")
        exe = str(pythonw) if pythonw.exists() else exe
    kwargs: dict = {"cwd": str(HERE), "stdin": subprocess.DEVNULL, "close_fds": True}
    if sys.platform.startswith("win"):
        kwargs["creationflags"] = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(
            subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    else:
        kwargs["start_new_session"] = True
    subprocess.Popen([exe, script], **kwargs)
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.flush()
        except Exception:
            pass
    os._exit(0)
