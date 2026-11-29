#!/usr/bin/env python3
"""The session nanny (SMADPickleBot #1214; Gene, 11/8/26 11:04 PM PT: "Yes tell snow to build session nanny in Gene
hook", after a background build sat 311 s on a dead build lock while its first line said "waiting for another Android
build", and Gene had to keep asking what the session was waiting on).

    nanny.py         PostToolUse: record a background Bash start; put a run that waits or went quiet in front of the session
                     Stop (the event's hook_event_name): a flagged run no Stop has shown yet holds the turn once

A background Bash call's result says "Command running in background with ID: <id>. Output is being written to: <path>",
so the start is recorded from the event alone ({id: command, path, started}), in a small state file per session
(NANNY_DIR, ~/.claude/session-nanny/<session>.json). At every later tool call each recorded run still running (its output
file has no "[exited with code" line yet) is read for size, age and the tail of its output, never the transcript and
no process list, and flagged when it:

- prints a wait ("waiting for", "still holds", "queued", "blocked", "lock" in its last lines), or
- has printed nothing in its first QUIET_S (30 s), or
- has not grown for STALL_S (120 s).

Each flag is told once as the tool result's context: the run's id, command, age and last line. A run whose command is
quiet by design (NANNY_QUIET, a regex; by default a `wait --for` mail pull, and since 1.22.2 a run piped through tail or
redirected to a file) is never flagged for being quiet. At Stop,
a flagged run still running that no Stop has shown yet holds the turn once (the release-profile gate's way), so the
session explains it or stops it. No model call; a missing or unreadable file is no flag. Standard library only.

A Workflow the session starts is watched too (1.43.0, chuang-platform-kit-tickets #197; Gene, 11/28/26 10:28 PM PT, after
a session ended its turn at 8:51 PM PT with a workflow it called 10-minute bounded still running, nothing woke it, and it
sat idle until his "what's going on here" 45 minutes later): its start is recorded from the Workflow tool's result (its
task id), and it runs until its task file, written whole when the run ends, appears in the session's tasks folder; a run
whose journal has not moved for GONE_S is taken as gone. A Stop while one runs holds the turn: arm a wake-up at the
run's bound (a background `sleep` re-invokes the session when it exits) or stay in the turn; since 1.43.1 (Black
Widow's check of 1.43.0, where a session could answer "armed" and end) every Stop holds again until a background run
started after the workflow is going, the armed wake-up, and a `sleep` is quiet by design, never "printed nothing";
inside a held Stop it lets go, so a session is never trapped. Past
BOUND_S (10 minutes, claude-shared's bound for a delegated build with its review) every tool result says so, at most
once every BOUND_EVERY_S, and the next Stop holds once more: stop it (TaskStop) and finish by hand from its journal, or
say why it runs on.
"""
import json
import os
import re
import sys
import time

QUIET_S = 30
STALL_S = 120
TAIL_BYTES = 4096
WAIT = re.compile(r'waiting for|still holds|\bqueued\b|\bblocked\b|\block\b', re.I)
STARTED = re.compile(r'running in background with ID: (\S+?)\.? Output is being written to: (.+?\.output)')
EXITED = '[exited with code'
# Quiet by design (1.22.2, SMADPickleBot #1277): a mail pull, and a run whose output reaches the task file only at its end,
# piped through tail or redirected to a file (11/9/26: a dock-push `| tail -5` and an app build `> build.log` flagged)
# and since 1.43.1 a wake-up (`sleep N`), which prints nothing by design
QUIET_OK = re.compile(os.environ.get('NANNY_QUIET') or
                      r'\bwait\s+--for\b|\|\s*tail\b|(?<![<>&\d])>\s*[^\s&|>]|(?:^|[;&|(]\s*)sleep\s+\d')
# A Workflow (1.43.0, kit #197)
WF_STARTED = re.compile(r'Workflow launched in background\. Task ID: (\S+)')
WF_DIR = re.compile(r'Transcript dir: (\S[^\r\n]*)')
BOUND_S = 600          # claude-shared: a delegated build with its review is bounded at 10 minutes
BOUND_EVERY_S = 300    # how often a run past its bound is said again on tool results
GONE_S = 3600          # a journal quiet this long is a run that ended without a task file (stopped, or the app restarted)
# 1.45.0 (kit #199): a Bash run recorded longer ago than this is gone, whatever its file says. keeper.py's first read of
# Snow White's state (11/28/26) found 25 runs counted as running, the oldest 11 days: killed runs, and outputs that
# never got the harness's exit line. Forgetting one stops the watching only; it never holds a turn.
RUN_MAX_S = 6 * 3600


def state_path(session: str) -> str:
    folder = os.environ.get('NANNY_DIR') or os.path.join(os.path.expanduser('~'), '.claude', 'session-nanny')
    return os.path.join(folder, f"{re.sub(r'[^A-Za-z0-9_.-]', '_', session or 'session')}.json")


def load(path: str) -> dict:
    try:
        with open(path, encoding='utf-8') as f:
            got = json.load(f)
        return got if isinstance(got, dict) else {}
    except (OSError, ValueError):
        return {}


def save(path: str, state: dict):
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path + '.tmp', 'w', encoding='utf-8') as f:
            json.dump(state, f)
        os.replace(path + '.tmp', path)
    except OSError:
        pass


def response_text(resp) -> str:
    """The tool result's text, whatever shape the harness gives it (a string, or a dict of stdout and stderr)."""
    if isinstance(resp, str):
        return resp
    if isinstance(resp, dict):
        return ' '.join(str(resp.get(k) or '') for k in ('stdout', 'stderr', 'output', 'message'))
    return str(resp or '')


# The fields a background start's result may name its task by (1.22.1: the hook's event carries the result's fields,
# never the sentence the session is shown, so 1.22.0 recorded no run in any session on 11/9/26).
ID_KEYS = ('backgroundTaskId', 'background_task_id', 'taskId', 'task_id', 'bash_id', 'shellId', 'shell_id')


def output_for(task: str, session: str = '', roots=None) -> str:
    """The task's output file, `<tmp>/claude/<project>/<session>/tasks/<task>.output`, by one glob under each root
    (NANNY_TASKS_ROOT, else the temp folder), this session's own folder first; '' when none is there."""
    import glob
    import tempfile
    for root in roots or [os.environ.get('NANNY_TASKS_ROOT') or tempfile.gettempdir()]:
        for pattern in ([os.path.join(root, 'claude', '*', session, 'tasks', f'{task}.output')] if session else []) + \
                       [os.path.join(root, 'claude', '*', '*', 'tasks', f'{task}.output')]:
            hits = glob.glob(pattern)
            if hits:
                return hits[0]
    return ''


def tasks_dir(session: str, roots=None) -> str:
    """This session's tasks folder, `<tmp>/claude/<project>/<session>/tasks`, the one that exists; '' when none does."""
    import glob
    import tempfile
    for root in roots or [os.environ.get('NANNY_TASKS_ROOT') or tempfile.gettempdir()]:
        hits = glob.glob(os.path.join(root, 'claude', '*', session, 'tasks')) if session else []
        if hits:
            return hits[0]
    return ''


def record_workflow(event: dict, state: dict, now: float) -> bool:
    """A Workflow start (1.43.0, kit #197), from the call's result: its task id (the result's `taskId`, or its sentence
    "Task ID: <id>"), the task file its end will write in this session's tasks folder, and its journal's folder; True
    when the state changed. A start it cannot read is kept as `unmatched`, as a Bash start's is."""
    resp = event.get('tool_response')
    text = response_text(resp) if not isinstance(resp, dict) else json.dumps(resp)
    task = str(resp.get('taskId') or '') if isinstance(resp, dict) else ''
    m = WF_STARTED.search(text)
    task = task or (m.group(1).rstrip('.') if m else '')
    folder = (str(resp.get('transcriptDir') or '') if isinstance(resp, dict) else '') or \
        ((WF_DIR.search(text) or [None, ''])[1] if WF_DIR.search(text) else '')
    tasks = tasks_dir(str(event.get('session_id') or ''))
    if not (task and tasks):
        state['unmatched'] = {'at': now, 'task': task, 'tool': 'Workflow',
                              'shape': sorted(resp) if isinstance(resp, dict) else type(resp).__name__, 'text': text[:200]}
        return True
    summary = (resp.get('summary') if isinstance(resp, dict) else '') or ''
    state.setdefault('runs', {})[task] = {'kind': 'workflow', 'command': f'Workflow: {summary}'[:300],
                                          'path': os.path.join(tasks, f'{task}.output'),
                                          'journal': os.path.join(folder, 'journal.jsonl') if folder else '',
                                          'started': now}
    return True


def record(event: dict, state: dict, now: float) -> bool:
    """A background Bash start, from the call's result; True when the state changed. The task and its output file are
    read from the result's sentence when it has one, else the task from its fields (ID_KEYS) and the file found by
    output_for; a start neither gives is kept as `unmatched` (the result's field names and its first words), so the
    next miss shows its real shape. A Workflow start is record_workflow's."""
    if event.get('tool_name') == 'Workflow':
        return record_workflow(event, state, now)
    if event.get('tool_name') != 'Bash' or not (event.get('tool_input') or {}).get('run_in_background'):
        return False
    resp = event.get('tool_response')
    m = STARTED.search(response_text(resp))
    task, path = (m.group(1), m.group(2).strip()) if m else ('', '')
    if not task and isinstance(resp, dict):
        task = next((str(resp[k]) for k in ID_KEYS if resp.get(k)), '')
        path = output_for(task, str(event.get('session_id') or '')) if task else ''
    if not (task and path):
        state['unmatched'] = {'at': now, 'task': task,
                              'shape': sorted(resp) if isinstance(resp, dict) else type(resp).__name__,
                              'text': response_text(resp)[:200]}
        return True
    state.setdefault('runs', {})[task] = {'command': str(event['tool_input'].get('command') or '')[:300],
                                          'path': path, 'started': now}
    return True


def look_workflow(run: dict, now: float) -> tuple:
    """A workflow's (running, flag kind or '', last line, age): running until its task file is there, or until its
    journal has not moved for GONE_S; 'past_bound' once it has run BOUND_S, else 'running' (every running workflow is
    one to hold a Stop for)."""
    if os.path.exists(run.get('path') or ''):
        return False, '', '', 0
    age = now - float(run.get('started') or now)
    try:
        moved = os.stat(run['journal']).st_mtime if run.get('journal') else float(run.get('started') or now)
    except OSError:
        moved = float(run.get('started') or now)
    if now - moved >= GONE_S:
        return False, '', '', 0
    return True, ('past_bound' if age >= BOUND_S else 'running'), '', age


def look(run: dict, now: float) -> tuple:
    """(running, flag kind or '', last line, age seconds) for one recorded run; an unreadable output is not running."""
    if run.get('kind') == 'workflow':
        return look_workflow(run, now)
    if now - float(run.get('started') or now) > RUN_MAX_S:
        return False, '', '', 0
    try:
        st = os.stat(run['path'])
        with open(run['path'], 'rb') as f:
            f.seek(max(0, st.st_size - TAIL_BYTES))
            tail = f.read().decode('utf-8', errors='replace')
    except (OSError, KeyError):
        return False, '', '', 0
    if EXITED in tail:
        return False, '', '', 0
    age = now - float(run.get('started') or now)
    lines = [ln.strip() for ln in tail.splitlines() if ln.strip()]
    last = lines[-1] if lines else ''
    quiet_ok = bool(QUIET_OK.search(run.get('command') or ''))
    if any(WAIT.search(ln) for ln in lines[-5:]):
        return True, 'waits', last, age
    if not quiet_ok and st.st_size == 0 and age >= QUIET_S:
        return True, 'silent', last, age
    if not quiet_ok and st.st_size > 0 and now - st.st_mtime >= STALL_S:
        return True, 'stalled', last, age
    return True, '', last, age


WHY = {'waits': 'its output says it is waiting', 'silent': f'it has printed nothing in its first {QUIET_S} s',
       'stalled': f'its output has not grown for {STALL_S} s'}


def line_for(task: str, run: dict, kind: str, last: str, age: float) -> str:
    if run.get('kind') == 'workflow':
        minutes = round(age / 60)
        what = run.get('command', '').removeprefix('Workflow: ')[:110]
        if kind == 'past_bound':
            return (f"workflow {task} ({what}) has run {minutes} min, past its "
                    f"{BOUND_S // 60}-minute bound: stop it (TaskStop {task}) and finish by hand from its journal, or say "
                    "why it runs on")
        return (f"workflow {task} ({what}) is still running ({minutes} min): arm a wake-up at "
                "its bound (a background `sleep` with run_in_background re-invokes you when it exits) or stay in the "
                "turn, then end it")
    return (f"background run {task} ({run.get('command', '')[:120]}), {round(age)} s old: {WHY[kind]}; "
            f"last line: {last[:200] or '(none)'}")


def post(event: dict, now: float) -> str:
    """The context for this tool result: each run newly flagged, once per run and kind; '' when none."""
    path = state_path(str(event.get('session_id') or ''))
    state = load(path)
    changed = record(event, state, now)
    told = []
    for task, run in list((state.get('runs') or {}).items()):
        running, kind, last, age = look(run, now)
        if not running:
            del state['runs'][task]
            changed = True
            continue
        if run.get('kind') == 'workflow':
            # quiet on tool results until its bound; past it, said again every BOUND_EVERY_S
            if kind == 'past_bound' and now - float(run.get('said_at') or 0) >= BOUND_EVERY_S:
                run['said_at'] = now
                changed = True
                told.append(line_for(task, run, kind, last, age))
            continue
        if kind and kind not in run.get('told', []):
            run.setdefault('told', []).append(kind)
            run['flagged'] = True
            changed = True
            told.append(line_for(task, run, kind, last, age))
    if changed:
        save(path, state)
    if not told:
        return ''
    return ('Session nanny (gene-hooks): ' + '; '.join(told) + '. Say what it is waiting on and whether to stop it '
            '(TaskStop), or fix what holds it; never leave it running unexplained.')


def stop(event: dict, now: float) -> str:
    """The reason to hold this Stop once: flagged runs still running that no Stop has shown; '' to let it end."""
    if event.get('stop_hook_active'):
        return ''
    path = state_path(str(event.get('session_id') or ''))
    state = load(path)
    held = []
    for task, run in list((state.get('runs') or {}).items()):
        running, kind, last, age = look(run, now)
        if not running:
            del state['runs'][task]
            continue
        if run.get('kind') == 'workflow':
            # kit #197: every Stop while it runs with nothing armed to wake the session (1.43.1, Black Widow's check of
            # 1.43.0: a hold the session answers "armed" without arming anything let it end), and once more past its
            # bound, armed or not. Armed is a background run started after the workflow that is still going.
            armed = any(r.get('kind') != 'workflow' and float(r.get('started') or 0) >= float(run.get('started') or 0)
                        and look(r, now)[0] for t, r in (state.get('runs') or {}).items() if t != task)
            if kind == 'past_bound' and not run.get('held_bound'):
                run['held_bound'] = True
                held.append(line_for(task, run, kind, last, age))
            elif not armed:
                held.append(line_for(task, run, 'running', last, age) + ' (nothing is armed to wake you yet)')
            continue
        kind = kind or (run.get('told') or [''])[-1]
        if run.get('flagged') and not run.get('held') and kind:
            run['held'] = True
            held.append(line_for(task, run, kind, last, age))
    save(path, state)
    if not held:
        return ''
    return ('Session nanny (gene-hooks): before this turn ends, ' + '; '.join(held) + '. Tell Gene in one line what it '
            'waits on and what happens next, or stop it; this holds once.')


def main(argv) -> int:
    try:
        event = json.load(sys.stdin)
    except ValueError:
        return 0
    if not isinstance(event, dict):
        return 0
    # The event names its hook (Stop, else PostToolUse); an argument still wins, for a hand run.
    mode = argv[1] if len(argv) > 1 else ('stop' if event.get('hook_event_name') == 'Stop' else 'post')
    now = time.time()
    try:
        if mode == 'stop':
            reason = stop(event, now)
            if reason:
                print(json.dumps({'decision': 'block', 'reason': reason}))
            return 0
        context = post(event, now)
        if context:
            print(json.dumps({'hookSpecificOutput': {'hookEventName': event.get('hook_event_name') or 'PostToolUse',
                                                     'additionalContext': context}}))
    except Exception as e:   # noqa: BLE001 - a hook that cannot check says so and gets out of the way
        print(json.dumps({'systemMessage': f'session nanny: {type(e).__name__}: {e}; background runs are NOT being watched'}))
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
