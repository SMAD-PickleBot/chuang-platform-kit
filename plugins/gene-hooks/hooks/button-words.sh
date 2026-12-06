#!/usr/bin/env bash
# PreToolUse on the wrap-up: a reply button never says ship, deploy, release or push (button-words.py;
# chuang-platform-kit-tickets#204, 12/5/26: "Yes, release it" was read as a ship word and shipped a dock).
# A hook blocks only on purpose: a missing .py or no Python says so and lets the call through.
here="$(dirname "${BASH_SOURCE[0]}")"   # not $0: boot.sh sources this file
py="$here/button-words.py"
warn() { printf '{"systemMessage":"button-words hook: %s; reply buttons are NOT being checked"}\n' "$1"; exit 0; }
[ -f "$py" ] || warn "$py not found"
case "$OSTYPE" in msys*|cygwin*) command -v python >/dev/null 2>&1 && exec python "$py" ;; esac
if command -v python3 >/dev/null 2>&1 && python3 -c '' >/dev/null 2>&1; then
  exec python3 "$py"
fi
command -v python >/dev/null 2>&1 || warn "no python on this box"
exec python "$py"
