#!/usr/bin/env python3
"""PreToolUse on Bash and PowerShell: a call that asks for two minutes or more runs with run_in_background, never in
the foreground, because the user cannot reach the session while it runs (Gene, 10/21/26 12:05 AM PT, after Black
Widow ran app/scripts/ship.py in the foreground twice and could not be reached for 7+ minutes: "why the fuck cannot
you get it in your head to run long running processes in the background?? put it in claude-shared, add it to a hook,
do something about it").

Refused (exit 2, the reason on stderr) when the call is not run_in_background and its own timeout is 120000 ms or more.
A call with no timeout needs no rule: Claude Code moves it to the background by itself at 120 s (measured on 2.1.354,
12/25/26). Anything unexpected exits 0: a broken hook must never trap a session.

Until 1.52.0 it also refused a list of commands by name (ship, builds, smokes, the full suites, pushes, run watches),
retired with Gene's yes (chuang-platform-kit-tickets #242, 12/25/26 8:28 PM PT): the list missed scripts whose paths had
moved and refused searches that only named one. The poll loop rule is poll-loop-guard.py and the PowerShell quote rule
powershell-quotes.py since 1.51.0.
"""
import json
import sys

LONG_TIMEOUT_MS = 120000


def reason(event: dict):
    """The refusal's reason, or None to allow."""
    if event.get('tool_name') not in ('Bash', 'PowerShell'):
        return None
    tin = event.get('tool_input') or {}
    if tin.get('run_in_background') is True:
        return None
    try:
        ms = int(tin.get('timeout') or 0)
    except (TypeError, ValueError):
        return None
    if ms < LONG_TIMEOUT_MS:
        return None
    return (f'Refused: a call with a {ms // 1000} s timeout can run over two minutes, and nobody can reach this session '
            f'while a foreground command runs. Rerun it with run_in_background: true and keep answering; you are told '
            f'when it ends (claude-shared CLAUDE.md, Liveness; Gene, 10/21/26).')


def main() -> int:
    try:
        why = reason(json.loads(sys.stdin.read() or '{}'))
    except Exception:   # noqa: BLE001 - never trap a session
        return 0
    if why:
        print(why, file=sys.stderr)
        return 2
    return 0


if __name__ == '__main__':
    sys.exit(main())
