#!/usr/bin/env python3
"""One place to read why a session's turn is held (1.45.0, chuang-platform-kit-tickets #199; Gene, 11/28/26 11:13 PM PT,
"Do kit 199").

    python keeper.py why --session <session id> [--cwd <project>]

Three hooks can hold a session's end of turn: the session nanny (nanny.py: its own background runs and workflows), and
do-now-gate.py's two holds, the "do it now" record a project leaves after a push and the idle hold on the card the
project's do-now command names. Each keeps its own small state; this reads all three, and the project's answer now,
and prints one block, without changing any of them. Standard library only; a part that cannot be read says so.
"""
import argparse
import importlib.util
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))


def _load(name: str, file: str):
    spec = importlib.util.spec_from_file_location(name, os.path.join(HERE, file))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def why(session: str, cwd: str = None, now: float = None, nanny=None, gate=None, ask=None) -> list:
    """The lines that say what may hold `session`'s turn, each part's state as its own hook keeps it."""
    now = time.time() if now is None else now
    nanny = nanny or _load('nanny', 'nanny.py')
    gate = gate or _load('do_now_gate', 'do-now-gate.py')
    lines = [f'keeper: session {session}']
    try:
        runs = (nanny.load(nanny.state_path(session)).get('runs') or {})
        if not runs:
            lines.append('  nanny: no background run or workflow recorded')
        for task, run in runs.items():
            running, kind, _last, age = nanny.look(run, now)
            what = 'workflow' if run.get('kind') == 'workflow' else 'background run'
            lines.append(f"  nanny: {what} {task} ({str(run.get('command') or '')[:80]}), {round(age)} s, "
                         f"{'running' if running else 'ended'}{', ' + kind if kind else ''}"
                         f"{', held' if run.get('held') else ''}")
    except Exception as e:   # noqa: BLE001
        lines.append(f'  nanny: unreadable ({type(e).__name__})')
    try:
        path = gate.record_path(session)
        with open(path, encoding='utf-8') as f:
            rec = json.load(f)
        lines.append(f"  do-now record: #{rec.get('ticket')}, left {round(now - float(rec.get('at') or now))} s ago")
    except OSError:
        lines.append('  do-now record: none')
    except Exception as e:   # noqa: BLE001
        lines.append(f'  do-now record: unreadable ({type(e).__name__})')
    try:
        with open(gate.idle_path(session), encoding='utf-8') as f:
            idle = json.load(f)
        lines.append(f"  idle hold: last held on #{idle.get('ticket')}, {round(now - float(idle.get('at') or now))} s ago")
    except OSError:
        lines.append('  idle hold: not held')
    except Exception as e:   # noqa: BLE001
        lines.append(f'  idle hold: unreadable ({type(e).__name__})')
    try:
        if ask is not None:
            got = ask(session)
        else:
            found = gate.project_command(cwd)
            got = gate.ask_project(found[0], found[1], session) if found else None
        if got is None:
            lines.append('  project: no .do-now.json command here')
        else:
            lines.append(f"  project: next card #{got.get('ticket')} {got.get('title') or ''}".rstrip()
                         if got.get('ticket') else '  project: no card to work')
    except Exception as e:   # noqa: BLE001
        lines.append(f'  project: could not be asked ({type(e).__name__})')
    return lines


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description='Why a session is held at its end of turn.')
    sub = p.add_subparsers(dest='cmd')
    w = sub.add_parser('why')
    w.add_argument('--session', default=os.environ.get('CLAUDE_CODE_SESSION_ID', ''))
    w.add_argument('--cwd', default=None)
    args = p.parse_args(argv)
    if args.cmd != 'why' or not args.session:
        p.print_usage()
        return 2
    print('\n'.join(why(args.session, args.cwd)))
    return 0


if __name__ == '__main__':
    sys.exit(main())
