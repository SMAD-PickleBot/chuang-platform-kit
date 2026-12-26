#!/usr/bin/env python3
"""The poll loop guard (plugins/gene-hooks/hooks/poll-loop-guard.py, run from stamp-gate.sh; chuang-platform-kit-tickets
#198, its own hook since #242): a foreground until/while loop that sleeps is refused, naming the session's next card
when the project gives one.

Run:  python tests/test-hooks-poll-loop-guard.py      (prints PASS/FAIL per case and `N failure(s)`)
"""
import importlib.util
import json
import os
import shutil
import bounded
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
HOOKS = os.path.join(HERE, '..', 'plugins', 'gene-hooks', 'hooks')
BASH = shutil.which('bash') or 'bash'
LOOP = 'until [ -s /tmp/claude/x/tasks/b1.output ]; do sleep 3; done; tail -3 /tmp/claude/x/tasks/b1.output'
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
    return run('poll-loop-guard.sh', {'tool_name': tool, 'tool_input': dict({'command': command}, **extra)}).returncode


def main():
    check('the positive case (kit #198): Black Widow\'s foreground poll loop on a task file is refused; the same in the '
          'background, a loop that never sleeps and a plain sleep are allowed; a PowerShell Start-Sleep loop is refused',
          [guard(LOOP), guard(LOOP, run_in_background=True), guard('while read f; do echo "$f"; done < list.txt'),
           guard('sleep 5'), guard('while (-not (Test-Path x)) { Start-Sleep -Seconds 3 }', tool='PowerShell'),
           guard('while true; do gh run view 1 --json status; sleep 10; done')],
          [2, 0, 0, 0, 2, 2])
    spec = importlib.util.spec_from_file_location('plg', os.path.join(HOOKS, 'poll-loop-guard.py'))
    plg = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(plg)
    ev = {'tool_name': 'Bash', 'tool_input': {'command': LOOP}, 'session_id': 's1'}
    named = plg.reason(ev, ask=lambda e: {'ticket': '2653', 'title': 'Cut the App run', 'how': 'python scripts/tickets.py start 2653'})
    none = plg.reason(ev, ask=lambda e: {})
    broken = plg.reason(ev, ask=lambda e: 1 / 0)
    check('  the reason names the next card and how to start it when the project gives one; none, or a failing ask, '
          'leaves the refusal without it',
          ('Your next card is #2653 Cut the App run: take it meanwhile (python scripts/tickets.py start 2653).' in named,
           'next card' in none, 'next card' in broken, 'A wait is a watch' in none),
          (True, False, False, True))
    check('  not a shell tool, and an unreadable event: allowed, never a trap',
          [guard(LOOP, tool='Read'), run('poll-loop-guard.sh', 'not json').returncode], [0, 0])
    # It rides stamp-gate.sh, which every open session runs from the newest install on every call.
    d = tempfile.mkdtemp()
    path = os.path.join(d, 't.jsonl')
    with open(path, 'w', encoding='utf-8') as f:
        f.write(json.dumps({'type': 'user', 'message': {'content': 'go'}}) + '\n')

    def gate(command, tool='Bash'):
        r = run('stamp-gate.sh', {'tool_name': tool, 'transcript_path': path, 'session_id': 's1',
                                  'tool_input': {'command': command}}, TMPDIR=d, TEMP=d, STAMP_GATE_WAIT='')
        return r.returncode, 'foreground poll loop' in r.stderr
    check('stamp-gate.sh refuses the loop through this guard, in Bash and in PowerShell whatever the case of Start-Sleep; '
          'a plain sleep passes',
          [gate(LOOP), gate('while ($true) { START-SLEEP 3 }', tool='PowerShell'), gate('sleep 5')],
          [(2, True), (2, True), (0, False)])
    shutil.rmtree(d, ignore_errors=True)
    print(f'\n{len(failures)} failure(s)')
    return 1 if failures else 0


if __name__ == '__main__':
    raise SystemExit(main())
