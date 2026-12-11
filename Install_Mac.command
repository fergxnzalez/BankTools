#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
trap 'echo "The installation stopped. Check the message above."; read -r -p "Press Enter to close..."' ERR
find_python() {
  local candidate
  for candidate in /Library/Frameworks/Python.framework/Versions/3.13/bin/python3 /Library/Frameworks/Python.framework/Versions/3.12/bin/python3 /opt/homebrew/bin/python3 /usr/local/bin/python3 /usr/bin/python3; do
    if [ -x "$candidate" ] && "$candidate" -c 'import sys,tkinter,venv; assert sys.version_info >= (3,10)' >/dev/null 2>&1; then
      printf '%s' "$candidate"
      return 0
    fi
  done
  return 1
}
if ! bt_python="$(find_python)"; then
  echo 'Official Python with Tk is needed. Its installer will open.'
  bt_tmp="$(mktemp -d)"
  curl -fsSL https://www.python.org/ftp/python/ -o "$bt_tmp/index.html"
  bt_versions="$(grep -Eo 'href="3\.13\.[0-9]+/"' "$bt_tmp/index.html" | sed -E 's/href="([^"]+)\/"/\1/' | sort -t. -k3,3nr | uniq)"
  bt_downloaded=0
  for bt_version in $bt_versions; do
    if curl -fsSL "https://www.python.org/ftp/python/$bt_version/python-$bt_version-macos11.pkg" -o "$bt_tmp/python.pkg"; then bt_downloaded=1; break; fi
  done
  if [ "$bt_downloaded" != 1 ]; then
    echo 'Could not download Python. Install the macOS version from https://www.python.org/downloads/macos/ and run this file again.'
    exit 1
  fi
  pkgutil --check-signature "$bt_tmp/python.pkg" > "$bt_tmp/signature.txt"
  grep -q 'Python Software Foundation' "$bt_tmp/signature.txt"
  open -W "$bt_tmp/python.pkg"
  if ! bt_python="$(find_python)"; then echo 'Finish the Python installation and open this installer again.'; exit 1; fi
  rm -rf "$bt_tmp"
fi
echo 'Installing the libraries in the private environment of the app...'
if [ ! -x .venv/bin/python ]; then "$bt_python" -m venv .venv; fi
.venv/bin/python -m pip install --disable-pip-version-check --prefer-binary -r requirements.txt
echo 'Installing PDF support (only needed for the Bank statements tab)...'
if ! .venv/bin/python -m pip install --disable-pip-version-check --prefer-binary --only-binary=cryptography -r requirements-pdf.txt; then
  echo ''
  echo 'WARNING: PDF support could not be installed on this Mac.'
  echo 'Average balances and Anonymize Excel work normally. The Bank statements tab will not read PDFs.'
  echo 'To add it later: install Apple developer tools (in Terminal: xcode-select --install) and run Install_Mac.command again.'
  echo ''
fi
echo 'Installing drag and drop (optional)...'
if ! .venv/bin/python -m pip install --disable-pip-version-check --prefer-binary -r requirements-extra.txt; then
  echo 'NOTE: drag and drop could not be installed; use the Browse buttons.'
fi
chmod +x Open_Mac.command
echo 'Creating BankTools.app in the Applications folder...'
if bt_app="$(.venv/bin/python -c 'import mac_app; print(mac_app.create(force=True))')"; then
  echo ''
  echo "Installation finished. BankTools is now in: $bt_app"
  echo 'Open it like any Mac program: Launchpad, Spotlight (Cmd+Space, type BankTools) or Applications.'
  echo 'Tip: drag it to the Dock to keep it there. Do not move or delete this folder: the app uses it.'
  open "$bt_app" || .venv/bin/python BankTools.py
else
  echo 'BankTools.app could not be created. Open BankTools with Open_Mac.command.'
  .venv/bin/python BankTools.py
fi
