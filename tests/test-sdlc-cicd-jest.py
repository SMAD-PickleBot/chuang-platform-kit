#!/usr/bin/env python3
"""chuang_sdlc.cicd.jest (#1188, phase 2 of #235): the app's Jest suites a pipeline change reaches, with the host's
places and words configured. SMADPickleBot's tests/test-pipeline-jest.py pins the selection on its real tree and every
run path through its shim; this suite pins what the host sets.

Pinned (the positive case first): another host's prefix and app folder select the suite that requires its script; its
jest command runs with the module's own flags after it, from its app folder; the diff runs in the configured repo; the
install hint is the host's words; an unknown setting is refused. Every jest run is a fake: no node starts.

Run:  python -B tests/test-sdlc-cicd-jest.py
"""
import contextlib
import json
import os
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
sys.path.insert(0, os.path.join(ROOT, 'src'))
sys.path.insert(0, os.path.join(ROOT, 'sdlc', 'src'))

from chuang_sdlc.cicd import jest as J  # noqa: E402

fails = []


def check(label, got, want):
    ok = got == want
    print(f"  {'PASS' if ok else 'FAIL'}  {label}")
    if not ok:
        print(f"        got  {got!r}\n        want {want!r}")
        fails.append(label)


@contextlib.contextmanager
def tree(files):
    base = tempfile.mkdtemp(prefix='kit-jest-t-')
    try:
        for rel, text in files.items():
            path = os.path.join(base, *rel.split('/'))
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, 'w', encoding='utf-8') as f:
                f.write(text)
        yield base
    finally:
        shutil.rmtree(base, ignore_errors=True)


keep = dict(J._SET)
with tree({'web/src/__tests__/deploy.test.ts': "const d = require('../../../tools/ci/deploy');\n",
           'tools/ci/deploy.js': "module.exports = require('./shared');\n", 'tools/ci/shared.js': '',
           'web/node_modules/.keep': ''}) as base:
    J.configure(root=base, app=os.path.join(base, 'web'), prefix='tools/', command=['yarn', 'jest'],
                install_hint='`yarn` in web/', temp_prefix='host-jest-')
    print('a host of its own')
    check('the positive case: the host prefix selects the suite reaching its script, through its relative require',
          (J.select(['tools/ci/shared.js']), J.select(['pipeline/x.js']), J.app_folder(), J.repo_root()),
          (['src/__tests__/deploy.test.ts'], [], os.path.join(base, 'web'), base))
    calls = []

    def run(args, **kw):
        calls.append((args, kw))
        if args[0] == 'git':
            return subprocess.CompletedProcess(args, 0, 'tools/ci/deploy.js\n', '')
        out = next(a for a in args if a.startswith('--outputFile=')).split('=', 1)[1]
        with open(out, 'w', encoding='utf-8') as f:
            json.dump({'success': True, 'numTotalTests': 2, 'numFailedTestSuites': 0, 'testResults': [
                {'name': os.path.join(base, 'web', 'src', '__tests__', 'deploy.test.ts'), 'status': 'passed'}]}, f)
        return subprocess.CompletedProcess(args, 0, '', '')
    changed = J.changed_files('a' * 40, run=run)
    ok, summary, _ = J.run_suites(['src/__tests__/deploy.test.ts'], run=run)
    check("  the diff runs in the repo; jest is the host's command with the module's flags after it, from the app folder",
          (changed, calls[0][1].get('cwd'), calls[1][0][:3], calls[1][0][-2:], calls[1][1].get('cwd'), ok),
          (['tools/ci/deploy.js'], base, ['yarn', 'jest', '--json'], ['--runTestsByPath', 'src/__tests__/deploy.test.ts'],
           os.path.join(base, 'web'), True))
with tree({'web/package.json': '{}'}) as base:
    J.configure(root=base, app=os.path.join(base, 'web'))
    ok, summary, _ = J.run_suites(['src/__tests__/deploy.test.ts'], run=run)
    check("  no packages: the host's own install words", (ok, 'run `yarn` in web/, then again' in summary), (False, True))
try:
    J.configure(nope=1)
    check('an unknown setting is refused', 'accepted', 'refused')
except TypeError:
    check('an unknown setting is refused', True, True)

print('selection edges')
with tree({'app/src/__tests__/a.test.ts': "// pipeline/x/run.js and pipeline/gone.\n",
           'app/src/__tests__/none.test.ts': 'nothing here\n', 'app/src/__tests__/note.md': 'pipeline/x/run.js',
           'app/src/plain.test.ts': "require('../../pipeline/x/run')", 'app/.hidden/__tests__/h.test.ts': 'pipeline/x/run.js',
           'app/node_modules/__tests__/n.test.ts': 'pipeline/x/run.js',
           'pipeline/x/run.js': "const a = require('./lib');\nimport b from '../../outside/z';\nconst c = require('./lib');\n",
           'pipeline/x/lib.js': "require('./data.json')", 'pipeline/x/data.json': '{}'}) as base:
    J.configure(root=base, app=None, prefix='pipeline/')
    m = J.suite_map()
    check('the positive case: a suite reaches a script, its relative requires and their json, and a removed name',
          sorted(m.get('src/__tests__/a.test.ts', ())),
          ['pipeline/gone', 'pipeline/x/data.json', 'pipeline/x/lib.js', 'pipeline/x/run.js'])
    check('  only suites under __tests__, not node_modules or dot folders, that name a prefix path', sorted(m),
          ['src/__tests__/a.test.ts'])
    check('  a removed script still selects its suite by its path without the extension',
          J.select(['pipeline/gone.js']), ['src/__tests__/a.test.ts'])
    check('  no diff to read selects every suite', J.select(None), ['src/__tests__/a.test.ts'])
    check('  blank and backslashed changes are cleaned', J.select(['', ' ', 'pipeline\\x\\lib.js']),
          ['src/__tests__/a.test.ts'])
    check('  a prefix change no suite reaches selects none', J.select(['pipeline/other.js', 'README.md']), [])
    check('  app_folder defaults to <root>/app', J.app_folder(), os.path.join(base, 'app'))
    check('  named_paths of nothing is empty; a sentence stop is left off', (J.named_paths(None),
          J.named_paths('see pipeline/a/b.js. and xpipeline/no')), (set(), {'pipeline/a/b.js'}))
    import builtins
    real_open = builtins.open
    unreadable = os.path.join(base, 'pipeline', 'x', 'run.js')

    def bad_open(path, *a, **kw):
        if os.path.abspath(str(path)) == os.path.abspath(unreadable) or str(path).endswith('a.test.ts'):
            raise OSError('denied')
        return real_open(path, *a, **kw)
    builtins.open = bad_open
    try:
        r = J.reach({'pipeline/x/run'}, base)
        m2 = J.suite_map()
    finally:
        builtins.open = real_open
    check('  an unreadable script is still reached but not followed; an unreadable suite is skipped',
          (sorted(r), m2), (['pipeline/x/run', 'pipeline/x/run.js'], {}))

print('the diff')
check('the positive case is pinned above; no before is no diff', (J.changed_files(''), J.changed_files('0' * 40)),
      (None, None))
check('  git refused is no diff', J.changed_files('abc', run=lambda a, **k: subprocess.CompletedProcess(a, 128, '', 'bad')),
      None)


def _no_drive(p):
    raise ValueError('drive')


check('  _rel falls back to the name when relpath refuses', J._rel('C:\\a\\b.ts', 'x', real=_no_drive), 'C:/a/b.ts')


def jest_writes(result, code=0, write=True):
    def run(args, **kw):
        if write:
            out = next(a for a in args if a.startswith('--outputFile=')).split('=', 1)[1]
            with open(out, 'w', encoding='utf-8') as f:
                f.write(result if isinstance(result, str) else json.dumps(result))
        return subprocess.CompletedProcess(args, code, 'out line', 'err line')
    return run


def raises(exc):
    def run(args, **kw):
        raise exc
    return run


print('run_suites')
with tree({'app/node_modules/.keep': ''}) as base:
    J.configure(root=base, app=None)
    app = os.path.join(base, 'app')
    s = ['src/__tests__/a.test.ts', 'src/__tests__/b.test.ts']
    good = {'success': True, 'numTotalTests': 3, 'testResults': [
        {'name': os.path.join(app, 'src', '__tests__', 'a.test.ts'), 'status': 'passed'},
        {'name': os.path.join(app, 'src', '__tests__', 'b.test.ts'), 'status': 'passed'}]}
    ok, summary, details = J.run_suites(s, run=jest_writes(good))
    check('the positive case: every suite passed', (ok, summary.startswith('2 app suite(s), 3 test(s) passed'), details),
          (True, True, []))
    check('  nothing to run passes with no node', J.run_suites([])[0], True)
    bad = {'success': False, 'numFailedTestSuites': 1, 'testResults': [
        {'name': os.path.join(app, 'src', '__tests__', 'a.test.ts'), 'status': 'failed',
         'message': '\x1b[31mexpect(x)\x1b[0m\n\n  at line 3\n'}]}
    ok, summary, details = J.run_suites(s, run=jest_writes(bad, code=1))
    check('  a failing suite and a suite jest never ran are both named, the message without colour',
          (ok, 'failed: src/__tests__/a.test.ts' in summary, 'not run by jest' in summary, details),
          (False, True, True, ['--- src/__tests__/a.test.ts ---', 'expect(x)', '  at line 3']))
    ok, summary, _ = J.run_suites(s, run=jest_writes(good, code=1))
    check('  a non-zero exit with every suite passed is still a failure, naming the exit', (ok, 'jest exited 1' in summary),
          (False, True))
    ok, summary, tail = J.run_suites(s, run=jest_writes('not json', code=2))
    check('  unreadable results fail with the output tail', (ok, 'wrote no results (exit 2)' in summary, tail),
          (False, True, ['err lineout line']))
    ok, summary, _ = J.run_suites(s, run=jest_writes(None, write=False))
    check('  no results file fails', (ok, 'wrote no results' in summary), (False, True))
    ok, summary, _ = J.run_suites(s, run=raises(subprocess.TimeoutExpired('jest', 5)), timeout=5)
    check('  a timeout fails naming the bound', (ok, 'within 5 s' in summary), (False, True))
    ok, summary, _ = J.run_suites(s, run=raises(OSError('no npx')))
    check('  a jest that cannot start fails naming why', (ok, 'could not start (no npx)' in summary), (False, True))

    print('main')
    import io
    out_file = os.path.join(base, 'picked.txt')
    keep_changed, keep_select, keep_run = J.changed_files, J.select, J.run_suites
    try:
        J.changed_files = lambda before, after: ['pipeline/a.js']
        J.select = lambda changed: ['src/__tests__/a.test.ts']
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            code = J.main(['select', '--before', 'abc', '--out', out_file])
        with open(out_file, encoding='utf-8') as f:
            written = f.read()
        check('the positive case: select prints and writes the suites', (code, '1 changed file(s)' in buf.getvalue(), written),
              (0, True, 'src/__tests__/a.test.ts\n'))
        J.changed_files = lambda before, after: None
        J.select = lambda changed: []
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            code = J.main(['select'])
        check('  select with no diff says so', (code, 'no diff to read' in buf.getvalue()), (0, True))
        J.run_suites = lambda suites: (suites == ['src/__tests__/a.test.ts'], 'summary', ['detail'])
        with open(out_file, 'w', encoding='utf-8') as f:
            f.write('src/__tests__/a.test.ts\n\n')
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            code = J.main(['run', '--suites', out_file])
        check('  run passes the selection and prints details then the summary', (code, buf.getvalue()),
              (0, 'detail\npipeline-jest: summary\n'))
        J.run_suites = lambda suites: (False, 'broke', [])
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            code = J.main(['run', '--suites', out_file])
        check('  a failed run is exit 1 and an ERROR line', (code, buf.getvalue()), (1, 'pipeline-jest: ERROR: broke\n'))
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            code = J.main(['run', '--suites', os.path.join(base, 'missing.txt')])
        check('  an unreadable selection is exit 1', (code, 'cannot read the selection' in buf.getvalue()), (1, True))
    finally:
        J.changed_files, J.select, J.run_suites = keep_changed, keep_select, keep_run

J._SET.clear()
J._SET.update(keep)

print(f'\n{len(fails)} failure(s)')
sys.exit(1 if fails else 0)
