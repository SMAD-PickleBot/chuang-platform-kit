#!/usr/bin/env python3
"""The PowerShell quote guard (plugins/gene-hooks/hooks/powershell-quotes.py, run from stamp-gate.sh; its own hook since
chuang-platform-kit-tickets #242). Windows PowerShell 5.1 strips the double quotes inside a quoted argument to a native
program (Gene, 10/24/26: "fix it so we do the right thing in the first place"): refused in PowerShell, background or
not; Bash untouched.

Run:  python tests/test-hooks-powershell-quotes.py      (prints PASS/FAIL per case and `N failure(s)`)
"""
import json
import os
import shutil
import bounded
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
HOOKS = os.path.join(HERE, '..', 'plugins', 'gene-hooks', 'hooks')
BASH = shutil.which('bash') or 'bash'
FILT = "gcloud logging read 'resource.type=\"cloud_run_job\" AND timestamp>=\"2026-10-24T06:40:00Z\"' --limit 60"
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


def guard(command, tool='PowerShell', **extra):
    return run('powershell-quotes.sh', {'tool_name': tool, 'tool_input': dict({'command': command}, **extra)}).returncode


def main():
    check('the positive case: a native program handed a quoted argument with inner double quotes is refused',
          [guard(FILT), guard(FILT, run_in_background=True),
           guard("gh run list --json databaseId --jq '.[] | \"\\(.databaseId)\"'"),
           guard("$x = 1; & git -c user.name=C commit -q -m @'\nSay \"hi\"\n'@"),
           guard("$j = gcloud logging read 'a=\"b\"' --format=json | ConvertFrom-Json")], [2] * 5)
    check('  the same in Bash, cmdlets, quotes without a double quote, and --% pass',
          [guard(FILT, tool='Bash'), guard("Select-String -Pattern 'a\"b' -Path x.txt"),
           guard("gcloud run jobs executions list --job smad-court-booking --format='table(name)'"),
           guard("git commit -q -m @'\nNo inner quotes here\n'@"),
           guard('gcloud logging read --% "a=\\"b\\""')], [0] * 5)
    check('  an unreadable event: allowed, never a trap', run('powershell-quotes.sh', 'not json').returncode, 0)
    # It rides stamp-gate.sh, which every open session runs from the newest install on every call.
    d = tempfile.mkdtemp()
    path = os.path.join(d, 't.jsonl')
    with open(path, 'w', encoding='utf-8') as f:
        f.write(json.dumps({'type': 'user', 'message': {'content': 'go'}}) + '\n')

    def gate(event):
        r = run('stamp-gate.sh', dict({'transcript_path': path, 'session_id': 's1'}, **event), TMPDIR=d, TEMP=d,
                STAMP_GATE_WAIT='')
        return r.returncode, 'strips the double quotes' in r.stderr
    call = {'tool_input': {'command': FILT}}
    check('stamp-gate.sh refuses it through this guard, with the tool named before the command or after it; Bash passes',
          [gate(dict({'tool_name': 'PowerShell'}, **call)), gate(dict(call, tool_name='PowerShell')),
           gate(dict({'tool_name': 'Bash'}, **call))],
          [(2, True), (2, True), (0, False)])
    shutil.rmtree(d, ignore_errors=True)
    print(f'\n{len(failures)} failure(s)')
    return 1 if failures else 0


if __name__ == '__main__':
    raise SystemExit(main())
