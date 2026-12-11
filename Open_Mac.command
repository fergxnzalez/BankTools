#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
if [ ! -x .venv/bin/python ]; then
  /bin/bash Install_Mac.command
else
  .venv/bin/python BankTools.py || { read -r -p 'An error occurred. Press Enter to close...'; exit 1; }
fi
