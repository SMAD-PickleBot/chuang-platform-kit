#!/usr/bin/env python3
"""hooks/button-words.py (chuang-platform-kit-tickets#204, 12/5/26: a reply button "Yes, release it" was sent as Gene's
prompt, read as a ship word and shipped a dock). Standard library only; the positive case first."""
import importlib.util
import io
import json
import os
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import bounded  # noqa: E402  (the suites' one way to start a process: tests/test-tests-bounded.py)

HERE = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'plugins', 'gene-hooks', 'hooks')
spec = importlib.util.spec_from_file_location('button_words', os.path.join(HERE, 'button-words.py'))
G = importlib.util.module_from_spec(spec)
spec.loader.exec_module(G)
FAILS = []


def check(label, got, want):
    print(('PASS  ' if got == want else 'FAIL  ') + label + ('' if got == want else f'\n        got  {got!r}\n        want {want!r}'))
    if got != want:
        FAILS.append(label)


def wrap(*labels, name='mcp__ccd_turn__wrap_up', raw=None):
    actions = raw if raw is not None else [{'label': x} for x in labels]
    return {'tool_name': name, 'tool_input': {'recap': 'r', 'ask': 'q?', 'actions': actions}}


def main_exit(stdin):
    keep_in, keep_err = sys.stdin, sys.stderr
    sys.stdin, sys.stderr = io.StringIO(stdin), io.StringIO()
    try:
        code = G.main()
        return code, sys.stderr.getvalue()
    finally:
        sys.stdin, sys.stderr = keep_in, keep_err


why = G.refused(wrap('Yes, release it'))
check('the positive case: "Yes, release it" is refused, naming the label and the word',
      (bool(why), '"Yes, release it"' in why, '"release"' in why), (True, True, True))
check('  each ship word is caught, any case and form',
      [bool(G.refused(wrap(x))) for x in ('Ship it', 'Deploy now', 'push it', 'Shipping', 'Released?', 'DEPLOYS')],
      [True] * 6)
check('  the second button is read too', bool(G.refused(wrap('Not now', 'Yes, ship it'))), True)
check('  labels that say the thing itself pass',
      [G.refused(wrap(x)) for x in ('Yes, tighten rules', '(a) Firebase sign-in', 'Apply it', 'Not now', 'Pushpin', 'Shipyard')],
      [''] * 6)
check("  an app action's own button is never a prompt, whatever its label",
      G.refused(wrap(raw=[{'action': 'commit', 'label': 'Ship it'}, {'action': 'create_pr'}])), '')
check('  another tool is never read', G.refused(wrap('Ship it', name='Bash')), '')
check('  actions sent as a JSON string are read',
      bool(G.refused(wrap(raw=json.dumps([{'label': 'Yes, release it'}])))), True)
check('  a malformed actions string, a non-list or a non-dict entry passes',
      [G.refused(wrap(raw='[not json')), G.refused(wrap(raw={'label': 'ship'})), G.refused(wrap(raw=['ship', None]))],
      ['', '', ''])
check('  main refuses with exit 2 and the reason on stderr',
      (main_exit(json.dumps(wrap('Release it')))[0], 'button-words' in main_exit(json.dumps(wrap('Release it')))[1]), (2, True))
check('  main lets a clean call, bad stdin and a non-dict event through',
      [main_exit(json.dumps(wrap('Yes, apply')))[0], main_exit('not json')[0], main_exit('[1]')[0]], [0, 0, 0])

hooks = json.load(open(os.path.join(HERE, 'hooks.json'), encoding='utf-8'))['hooks']['PreToolUse']
wired = [h for h in hooks if any('button-words.sh' in c['command'] for c in h['hooks'])]
import re
check('  hooks.json wires it once on PreToolUse, its matcher taking the wrap-up and nothing else',
      (len(wired), bool(re.fullmatch(wired[0]['matcher'], 'mcp__ccd_turn__wrap_up')) if wired else None,
       bool(re.fullmatch(wired[0]['matcher'], 'Bash')) if wired else None), (1, True, False))

sh = os.path.join(HERE, 'button-words.sh').replace('\\', '/')
try:
    done = bounded.run(['bash', sh], input=json.dumps(wrap('Yes, release it')), capture_output=True, text=True, timeout=30)
    check('  the launcher runs the gate: exit 2 on a ship word', done.returncode, 2)
except (OSError, subprocess.TimeoutExpired) as e:
    print(f'SKIP  the launcher (no bash: {e})')

print(f'{len(FAILS)} failure(s)')
sys.exit(1 if FAILS else 0)
