#!/usr/bin/env python3
"""The session nanny (plugins/gene-hooks/hooks/nanny.py, SMADPickleBot #1214; Gene, 11/8/26 11:04 PM PT): a background
Bash run is recorded from its start's result; one that prints a wait, prints nothing for its first 30 s, or stops growing
for 120 s is told once as the next tool result's context, and holds the turn's Stop once; a finished run, a quiet-by-design
mail pull and a growing run are left alone.

Run:  python tests/test-hooks-nanny.py      (prints PASS/FAIL per case and `N failure(s)`)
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
spec = importlib.util.spec_from_file_location('nanny', os.path.join(HOOKS, 'nanny.py'))
N = importlib.util.module_from_spec(spec)
spec.loader.exec_module(N)
failures = []


def check(label, got, want):
    ok = got == want
    print(f"  {'PASS' if ok else 'FAIL'}  {label}" + ('' if ok else f'\n        got  {got!r}\n        want {want!r}'))
    if not ok:
        failures.append(label)


def start(folder, task, command='python build.py', text=''):
    """A background start's event, and its output file holding `text`."""
    out = os.path.join(folder, f'{task}.output')
    with open(out, 'w', encoding='utf-8') as f:
        f.write(text)
    return out, {'session_id': 's1', 'tool_name': 'Bash', 'tool_input': {'command': command, 'run_in_background': True},
                 'tool_response': {'stdout': f'Command running in background with ID: {task}. Output is being written to: {out}. '
                                             'You will be notified when it completes'}}


def other():
    return {'session_id': 's1', 'tool_name': 'Read', 'tool_input': {}, 'tool_response': 'x'}


def main():
    d = tempfile.mkdtemp()
    os.environ['NANNY_DIR'] = os.path.join(d, 'state')
    t0 = 1_000_000.0

    # the positive case: a run that prints a wait is told at the next tool call, once
    _out, ev = start(d, 'b1', 'python android_build.py build', 'android build of abc\nwaiting for another Android build (pid 124028)\n')
    first = N.post(ev, t0)
    again = N.post(other(), t0 + 5)
    check('the positive case: a run printing "waiting for" is told at the next tool call with its id, command, age and last line, once',
          ('background run b1 (python android_build.py build), 0 s old: its output says it is waiting' in first,
           'last line: waiting for another Android build (pid 124028)' in first, again), (True, True, ''))

    # the Stop holds once for it, then lets the turn end
    held = N.stop({'session_id': 's1'}, t0 + 10)
    then = N.stop({'session_id': 's1'}, t0 + 20)
    active = N.stop({'session_id': 's1', 'stop_hook_active': True}, t0 + 30)
    check('  the Stop holds once for a flagged run still running, then ends; never inside a held Stop',
          ('before this turn ends, background run b1' in held, then, active), (True, '', ''))

    # silent for 30 s, stalled for 120 s, a finished run, a quiet mail pull
    _o2, ev2 = start(d, 'b2', 'python slow.py', '')
    N.post(ev2, t0)
    silent_early = N.post(other(), t0 + 10)
    silent = N.post(other(), t0 + 31)
    o3, ev3 = start(d, 'b3', 'python steps.py', 'step 1\n')
    os.utime(o3, (t0, t0))
    N.post(ev3, t0)
    stalled = N.post(other(), t0 + 121)
    _o4, ev4 = start(d, 'b4', 'python done.py', 'all done\n[exited with code 0]\n')
    N.post(ev4, t0)
    done_line = N.post(other(), t0 + 300)
    _o5, ev5 = start(d, 'b5', 'python scripts/session-mail.py wait --for "Snow White"', '')
    N.post(ev5, t0)
    mail = N.post(other(), t0 + 600)
    check('  nothing for 30 s is "printed nothing", 121 s without growing is "not grown"; a finished run and a quiet mail pull are left alone',
          (silent_early.count('b2'), 'b2 (python slow.py), 31 s old: it has printed nothing in its first 30 s' in silent,
           'b3 (python steps.py), 121 s old: its output has not grown for 120 s' in stalled, 'b4' in done_line, 'b5' in mail),
          (0, True, True, False, False))

    # 1.22.2 (#1277): a run piped through tail or redirected to a file writes its task file only at its end; a run
    # that redirects only stderr (2>&1) is still watched
    _o7, ev7 = start(d, 'b7', 'python pipeline/desktop/dock-push.py --session "Snow White" 2>&1 | tail -4', '')
    _o8, ev8 = start(d, 'b8', 'python pipeline/shared/app/artifact.py build --full > /d/tmp/build.log 2>&1', '')
    _o9, ev9 = start(d, 'b9', 'python slow.py 2>&1', '')
    for ev in (ev7, ev8, ev9):
        N.post(ev, t0)
    quiet = N.post(other(), t0 + 600)
    check('  a run through tail or into a log file is never "printed nothing"; one that only joins stderr still is',
          ('b7' in quiet, 'b8' in quiet, 'b9 (python slow.py 2>&1)' in quiet), (False, False, True))

    # a foreground call is nothing
    fg = {'session_id': 's2', 'tool_name': 'Bash', 'tool_input': {'command': 'ls'}, 'tool_response': 'a b'}
    check('  a foreground call is nothing', (N.post(fg, t0), N.record(fg, {}, t0)), ('', False))

    # through the launcher: the JSON the harness reads
    os.environ['NANNY_DIR'] = os.path.join(d, 'state2')
    _o6, ev6 = start(d, 'b6', 'python lock.py', 'the build lock still holds\n')
    r = bounded.run([BASH, os.path.join(HOOKS, 'nanny.sh')], input=json.dumps(dict(ev6, hook_event_name='PostToolUse')),
                       capture_output=True, text=True, timeout=30, env=os.environ)
    got = json.loads(r.stdout or '{}')
    check('  the launcher prints additionalContext for PostToolUse and exits 0',
          (r.returncode, 'still holds' in got.get('hookSpecificOutput', {}).get('additionalContext', '')), (0, True))
    r = bounded.run([BASH, os.path.join(HOOKS, 'nanny.sh')], input=json.dumps({'session_id': 's9', 'hook_event_name': 'Stop'}),
                       capture_output=True, text=True, timeout=30, env=os.environ)
    held_r = bounded.run([BASH, os.path.join(HOOKS, 'nanny.sh')], input=json.dumps({'session_id': 's1', 'hook_event_name': 'Stop'}),
                            capture_output=True, text=True, timeout=30, env=dict(os.environ, NANNY_DIR=os.path.join(d, 'state2')))
    check('  the event names the hook: a Stop with nothing flagged prints nothing; one with a flagged run prints the block',
          (r.returncode, r.stdout.strip(), json.loads(held_r.stdout or '{}').get('decision')), (0, '', 'block'))

    # 1.22.1: the hook's event carries the result's fields, not the sentence the session is shown: the task from its
    # id field, its output found under the temp folder's claude/<project>/<session>/tasks/, this session's first
    roots = os.path.join(d, 'tmp')
    mine = os.path.join(roots, 'claude', 'D--code-app', 's7', 'tasks')
    os.makedirs(mine)
    with open(os.path.join(mine, 'bq1.output'), 'w', encoding='utf-8') as f:
        f.write('waiting for the lock\n')
    os.environ['NANNY_TASKS_ROOT'] = roots
    os.environ['NANNY_DIR'] = os.path.join(d, 'state3')
    ev = {'session_id': 's7', 'tool_name': 'Bash', 'tool_input': {'command': 'python ship.py', 'run_in_background': True},
          'tool_response': {'stdout': '', 'stderr': '', 'interrupted': False, 'backgroundTaskId': 'bq1'}}
    told = N.post(ev, t0)
    check('  a start whose result names its task by a field is recorded, its output found, and its wait told',
          ('background run bq1 (python ship.py)' in told, 'waiting for the lock' in told), (True, True))
    odd = {'session_id': 's7', 'tool_name': 'Bash', 'tool_input': {'command': 'x', 'run_in_background': True},
           'tool_response': {'stdout': 'started', 'somethingElse': 1}}
    N.post(odd, t0)
    kept = N.load(N.state_path('s7')).get('unmatched') or {}
    check('  a start neither way names keeps its shape for the next miss to read, and is not a run',
          (kept.get('shape'), kept.get('text', '').strip(),
           # by the run's command, never a letter in the dict's text: the other run's path is under a random mkdtemp
           # folder, and an `x` in its name failed this case at random (11/9/26 9:55 AM and 12:05 PM PT)
           any(r.get('command') == 'x' for r in (N.load(N.state_path('s7')).get('runs') or {}).values())),
          (['somethingElse', 'stdout'], 'started', False))
    os.environ.pop('NANNY_TASKS_ROOT', None)

    # 1.43.0 (kit #197; Gene, 11/28/26 10:28 PM PT, after a session ended its turn with its own workflow running and sat
    # idle 45 minutes): a Workflow start is recorded from its result, holds the Stop once while it runs, is said on tool
    # results past its 10-minute bound and holds once more there; its task file ends it, and a quiet journal is gone
    roots = os.path.join(d, 'tmp2')
    tasks = os.path.join(roots, 'claude', 'D--code-app', 'w1', 'tasks')
    os.makedirs(tasks)
    journal_dir = os.path.join(d, 'wf_abc')
    os.makedirs(journal_dir)
    with open(os.path.join(journal_dir, 'journal.jsonl'), 'w', encoding='utf-8') as f:
        f.write('{"type": "launched"}\n')
    os.environ['NANNY_TASKS_ROOT'] = roots
    os.environ['NANNY_DIR'] = os.path.join(d, 'state4')
    wf = {'session_id': 'w1', 'tool_name': 'Workflow', 'tool_input': {'script': '...'},
          'tool_response': {'taskId': 'wq1', 'runId': 'wf_abc', 'summary': 'Scope two App cuts', 'status': 'async_launched',
                            'transcriptDir': journal_dir, 'taskType': 'workflow'}}
    started = N.post(wf, t0)
    os.utime(os.path.join(journal_dir, 'journal.jsonl'), (t0 + 60, t0 + 60))
    held1 = N.stop({'session_id': 'w1'}, t0 + 60)
    # 1.43.1 (Black Widow's check): a Stop with nothing armed holds again; inside a held Stop it lets go
    held1_again = N.stop({'session_id': 'w1'}, t0 + 70)
    inside = N.stop({'session_id': 'w1', 'stop_hook_active': True}, t0 + 71)
    wake = os.path.join(tasks, 'bs1.output')
    open(wake, 'w', encoding='utf-8').close()
    N.post({'session_id': 'w1', 'tool_name': 'Bash', 'tool_input': {'command': 'sleep 540', 'run_in_background': True},
            'tool_response': {'stdout': f'Command running in background with ID: bs1. Output is being written to: {wake}. '}},
           t0 + 75)
    armed = N.stop({'session_id': 'w1'}, t0 + 80)
    early = N.post(other_w := {'session_id': 'w1', 'tool_name': 'Read', 'tool_input': {}, 'tool_response': 'x'}, t0 + 120)
    os.utime(os.path.join(journal_dir, 'journal.jsonl'), (t0 + 600, t0 + 600))
    past = N.post(other_w, t0 + 601)
    past_soon = N.post(other_w, t0 + 700)
    past_later = N.post(other_w, t0 + 902)
    held2 = N.stop({'session_id': 'w1'}, t0 + 903)
    held2_again = N.stop({'session_id': 'w1'}, t0 + 904)
    check('the positive case (kit #197): a running workflow holds every Stop until a wake-up is armed (never inside a '
          'held Stop), says nothing on tool results before its bound, past it every 5 minutes, and holds the Stop once '
          'more there; the armed sleep is never "printed nothing"',
          (started, 'workflow wq1 (Scope two App cuts) is still running (1 min): arm a wake-up' in held1,
           'nothing is armed to wake you yet' in held1_again, inside, armed,
           early, 'has run 10 min, past its 10-minute bound: stop it (TaskStop wq1)' in past, past_soon,
           'has run 15 min' in past_later, 'printed nothing' in past + past_later, 'past its 10-minute bound' in held2,
           held2_again),
          ('', True, True, '', '', '', True, '', True, False, True, ''))
    with open(os.path.join(tasks, 'wq1.output'), 'w', encoding='utf-8') as f:
        f.write('{"summary": "done"}')
    done_wf = (N.post(other_w, t0 + 1000), N.stop({'session_id': 'w1'}, t0 + 1001),
               'wq1' in (N.load(N.state_path('w1')).get('runs') or {}))
    check('  its task file ends it: no line, no hold, and the run is forgotten', done_wf, ('', '', False))
    wf2 = dict(wf, tool_response=dict(wf['tool_response'], taskId='wq2'))
    N.post(wf2, t0)
    quiet_gone = N.stop({'session_id': 'w1'}, t0 + 600 + N.GONE_S + 60)   # the journal last moved at t0 + 600
    check('  a workflow whose journal has not moved for an hour is gone: no hold', quiet_gone, '')
    sentence = {'session_id': 'w1', 'tool_name': 'Workflow', 'tool_input': {},
                'tool_response': 'Workflow launched in background. Task ID: wq3\nSummary: x\nTranscript dir: ' + journal_dir}
    N.post(sentence, t0)
    check("  a start read from the result's sentence is recorded the same way",
          (N.load(N.state_path('w1')).get('runs') or {}).get('wq3', {}).get('kind'), 'workflow')
    r = bounded.run([BASH, os.path.join(HOOKS, 'nanny.sh')],
                    input=json.dumps(dict(wf, hook_event_name='PostToolUse', session_id='w9')),
                    capture_output=True, text=True, timeout=30,
                    env=dict(os.environ, NANNY_DIR=os.path.join(d, 'state5')))
    # w9 has no tasks folder, so the start is kept as `unmatched`: the state file written is what proves Python ran
    check("  the launcher's fast path lets a Workflow call through to Python, which records it",
          (r.returncode, (N.load(os.path.join(d, 'state5', 'w9.json')).get('unmatched') or {}).get('tool')),
          (0, 'Workflow'))
    # 1.45.0 (kit #199): a Bash run recorded over RUN_MAX_S ago is gone, its file never read again
    _o10, ev10 = start(d, 'b10', 'python never-ended.py', 'step 1\n')
    os.environ['NANNY_DIR'] = os.path.join(d, 'state6')
    N.post(dict(ev10, session_id='s6'), t0)
    old = N.post({'session_id': 's6', 'tool_name': 'Read', 'tool_input': {}, 'tool_response': 'x'}, t0 + N.RUN_MAX_S + 1)
    check('  a run recorded over six hours ago is forgotten: no line, no hold, gone from the state',
          (old, N.stop({'session_id': 's6'}, t0 + N.RUN_MAX_S + 2), N.load(N.state_path('s6')).get('runs')), ('', '', {}))

    # keeper.py why (1.45.0, kit #199): one block of what may hold a session, each part read as its own hook keeps it
    kspec = importlib.util.spec_from_file_location('keeper', os.path.join(HOOKS, 'keeper.py'))
    K = importlib.util.module_from_spec(kspec)
    kspec.loader.exec_module(K)

    class Gate:
        def record_path(self, s):
            return os.path.join(d, 'none.json')

        def idle_path(self, s):
            p = os.path.join(d, 'idle.json')
            with open(p, 'w', encoding='utf-8') as f:
                json.dump({'at': t0, 'ticket': '2653'}, f)
            return p
    os.environ['NANNY_DIR'] = os.path.join(d, 'state4')
    lines = K.why('w1', now=t0 + 30, nanny=N, gate=Gate(), ask=lambda s: {'ticket': '2654', 'title': 'Cut the publish'})
    check('the positive case (keeper why): the session\'s runs, its do-now record, its idle hold and the project\'s card, '
          'one line each',
          (lines[0], any(ln.startswith('  nanny: workflow wq3') for ln in lines), '  do-now record: none' in lines,
           '  idle hold: last held on #2653, 30 s ago' in lines, '  project: next card #2654 Cut the publish' in lines),
          ('keeper: session w1', True, True, True, True))
    check('  a project with no command, or no card, says so',
          (K.why('w1', now=t0, nanny=N, gate=Gate(), ask=lambda s: None)[-1],
           K.why('w1', now=t0, nanny=N, gate=Gate(), ask=lambda s: {})[-1]),
          ('  project: no .do-now.json command here', '  project: no card to work'))
    os.environ.pop('NANNY_TASKS_ROOT', None)
    print(f'{len(failures)} failure(s)')
    return 1 if failures else 0


if __name__ == '__main__':
    raise SystemExit(main())
