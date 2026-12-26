#!/usr/bin/env python3
"""The foreground guard (plugins/gene-hooks/hooks/foreground-guard.py, run from stamp-gate.sh on a Bash or PowerShell
call that sets a timeout; Gene, 10/21/26 12:05 AM PT: "run long running processes in the background ... add it to a
hook"): a call whose timeout is two minutes or more is refused in the foreground and allowed with run_in_background.
Its list of commands by name was retired in 1.52.0 (chuang-platform-kit-tickets #242).

Run:  python tests/test-hooks-foreground-guard.py      (prints PASS/FAIL per case and `N failure(s)`)
"""
import json
import os
import shutil
import bounded
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
HOOKS = os.path.join(HERE, '..', 'plugins', 'gene-hooks', 'hooks')
BASH = shutil.which('bash') or 'bash'
failures = []


def check(label, got, want):
    ok = got == want
    print(f"  {'PASS' if ok else 'FAIL'}  {label}" + ('' if ok else f'\n        got  {got!r}\n        want {want!r}'))
    if not ok:
        failures.append(label)


def run(script, event, **env):
    text = event if isinstance(event, str) else json.dumps(event)
    return bounded.run([BASH, os.path.join(HOOKS, script)], input=text, capture_output=True, text=True, timeout=30,
                       env=dict(os.environ, **env))


def guard(command, tool='Bash', **extra):
    return run('foreground-guard.sh', {'tool_name': tool, 'tool_input': dict({'command': command}, **extra)}).returncode


def main():
    check('the positive case: a two-minute timeout in the foreground is refused, in Bash and PowerShell, and longer ones',
          [guard('python tests/test-x.py', timeout=120000), guard('python tests/test-x.py', tool='PowerShell', timeout=120000),
           guard('ls', timeout=600000)], [2, 2, 2])
    check('  the same in the background, a shorter timeout, no timeout and one that is no number pass',
          [guard('python tests/test-x.py', timeout=600000, run_in_background=True), guard('ls', timeout=119999), guard('ls'),
           guard('ls', timeout='soon')], [0, 0, 0, 0])
    check('no command is refused by its name since 1.52.0 (kit #242): Claude Code moves it to the background at 120 s',
          [guard(c) for c in ('python app/scripts/ship.py --push', 'git push', 'gh run watch 1', 'python -m pytest -n auto',
                              'grep -n "eas build" CLAUDE.md')], [0] * 5)
    check('its other two rules are hooks of their own since 1.51.0: a poll loop and inner double quotes pass here',
          [guard('until [ -s x ]; do sleep 3; done'), guard("gh run list --jq '.[] | \"x\"'", tool='PowerShell')], [0, 0])
    check('  not a shell tool, and an unreadable event: allowed, never a trap',
          [guard('ls', tool='Read', timeout=600000), run('foreground-guard.sh', 'not json').returncode], [0, 0])
    # It rides stamp-gate.sh, which every open session runs from the newest install on every call.
    d = tempfile.mkdtemp()
    path = os.path.join(d, 't.jsonl')
    with open(path, 'w', encoding='utf-8') as f:
        f.write(json.dumps({'type': 'user', 'message': {'content': 'go'}}) + '\n')

    def gate(**tool_input):
        r = run('stamp-gate.sh', {'tool_name': 'Bash', 'transcript_path': path, 'session_id': 's1', 'tool_input': tool_input},
                TMPDIR=d, TEMP=d, STAMP_GATE_WAIT='')
        return r.returncode, 'run_in_background' in r.stderr
    check('stamp-gate.sh refuses a ten-minute call through the guard, its reason on stderr; a short one and one with no '
          'timeout pass',
          [gate(command='ls', timeout=600000), gate(command='ls', timeout=5000), gate(command='git push')],
          [(2, True), (0, False), (0, False)])
    shutil.rmtree(d, ignore_errors=True)
    print(f'\n{len(failures)} failure(s)')
    return 1 if failures else 0


if __name__ == '__main__':
    raise SystemExit(main())
