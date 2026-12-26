"""PreToolUse on Bash and PowerShell: a foreground poll loop is refused whatever its timeout, an `until` or `while` loop
that sleeps (WAIT_LOOP). In foreground-guard.py from 1.44.0 to 1.50.0; its own hook since 1.51.0
(chuang-platform-kit-tickets #242), its rules unchanged.

Why (chuang-platform-kit-tickets #198; Gene, 11/28/26 10:44 PM PT, "Yes" to the keeper): Black Widow's transcript of
9:42 to 10:22 PM PT that night held about seven of them, `until [ -s <task file> ]; do sleep 3; done`, about 10 minutes
of waiting inside her turns while two cards sat queued in her Shipyard, which no Stop hook could see. The reason says to
wait in the background (the harness tells the session when a background run ends), and when the project's do-now
command (do-now-gate.py's `.do-now.json`) names the session's next card, to take it meanwhile.

Refused with exit 2, the reason on stderr. Anything unexpected exits 0: a broken hook must never trap a session.
Standard library only; tests/test-hooks-poll-loop-guard.py.
"""
import importlib.util
import json
import os
import re
import sys

# `until`/`while ...; do ... sleep N ...; done`, in bash or PowerShell's `while (...) { Start-Sleep ... }`.
WAIT_LOOP = re.compile(r'\b(?:until|while)\b[^\n]*?\bdo\b[^\n]*?\bsleep\s+\d|'
                       r'\b(?:while|do)\s*[({].*?\bStart-Sleep\b', re.I | re.S)


def next_card(event: dict, ask=None) -> str:
    """' Your next card is #N <title>: take it meanwhile (<how>).' from the project's do-now command, the Stop hook's
    own question (do-now-gate.py ask_project, 2.5 s at most), or '' when the project names none or cannot be asked.
    `ask` a suite's stand-in for (event) -> {ticket, title, how}."""
    try:
        if ask is not None:
            got = ask(event) or {}
        else:
            spec = importlib.util.spec_from_file_location('do_now_gate', os.path.join(os.path.dirname(
                os.path.abspath(__file__)), 'do-now-gate.py'))
            gate = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(gate)
            found = gate.project_command(event.get('cwd') or None)
            got = gate.ask_project(found[0], found[1], str(event.get('session_id') or '')) if found else {}
        ticket = re.sub(r'\D', '', str((got or {}).get('ticket') or ''))
        if not ticket:
            return ''
        title = re.sub(r'\s+', ' ', str(got.get('title') or '')).strip()[:120]
        how = re.sub(r'\s+', ' ', str(got.get('how') or '')).strip()[:160]
        return f" Your next card is #{ticket}{' ' + title if title else ''}: take it meanwhile" + (f' ({how})' if how else '') + '.'
    except Exception:   # noqa: BLE001 - the refusal stands without the card
        return ''


def reason(event: dict, ask=None):
    """The refusal's reason, or None to allow."""
    if event.get('tool_name') not in ('Bash', 'PowerShell'):
        return None
    tin = event.get('tool_input') or {}
    if tin.get('run_in_background') is True or not WAIT_LOOP.search(str(tin.get('command') or '')):
        return None
    return ('Refused: a foreground poll loop (until/while ... sleep) holds this session waiting, and nobody can reach '
            'it meanwhile. A wait is a watch: run what you wait on with run_in_background (you are told when it '
            'ends), or end the turn with a background `sleep` as the wake-up, and work in between (claude-shared '
            'CLAUDE.md, "A wait is a watch, never a poll loop"; kit #198).' + next_card(event, ask))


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
