#!/usr/bin/env bash
# PreToolUse on PowerShell, run by stamp-gate.sh (powershell-quotes.py): a call whose inner double quotes PowerShell 5.1
# would strip is refused. Its launcher: whichever Python this box has (`python` first: on Windows `python3` can be the
# Store's empty alias). No script or no Python: the call goes ahead unchecked, never trapped.
here="$(dirname "${BASH_SOURCE[0]}")"   # not $0: boot.sh sources this file
[ -f "$here/powershell-quotes.py" ] || exit 0
for py in python python3; do
  if command -v "$py" >/dev/null 2>&1 && "$py" -c 'import json' >/dev/null 2>&1; then
    exec "$py" "$here/powershell-quotes.py"
  fi
done
exit 0
