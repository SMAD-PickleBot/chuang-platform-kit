#!/usr/bin/env python3
"""The kit's coverage run (SMADPickleBot #3201): tests/conftest.py's suite command under KIT_COVERAGE=1 and
scripts/coverage_report.py's figures, by distribution, over every module whether a suite reached it or not.

Nothing is measured here: the analysis is a fake.

Run:  python -B tests/test-coverage-report.py
"""
import importlib.util
import os
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
sys.path.insert(0, os.path.join(ROOT, 'tests'))

import conftest  # noqa: E402

spec = importlib.util.spec_from_file_location('kit_coverage', os.path.join(ROOT, 'scripts', 'coverage_report.py'))
C = importlib.util.module_from_spec(spec)
spec.loader.exec_module(C)

fails = []


def check(label, got, want):
    ok = got == want
    print(f"  {'PASS' if ok else 'FAIL'}  {label}")
    if not ok:
        print(f"        got  {got!r}\n        want {want!r}")
        fails.append(label)


# The positive case: under KIT_COVERAGE=1 a suite runs under coverage, one data file per process, over the three sources.
cmd = conftest.suite_command('tests/test-x.py', {'KIT_COVERAGE': '1'})
check("under KIT_COVERAGE=1 a suite runs under coverage run --parallel-mode",
      (cmd[:6], cmd[-1]), ([sys.executable, '-B', '-m', 'coverage', 'run', '--parallel-mode'], 'tests/test-x.py'))
check("  its data file is the kit's .coverage and its sources are the three distributions",
      (cmd[6], cmd[7].split('=', 1)[1].split(',')),
      ('--data-file=' + os.path.join(ROOT, '.coverage'), [os.path.join(ROOT, s) for s in conftest.SOURCES]))
for env in ({}, {'KIT_COVERAGE': '0'}, {'KIT_COVERAGE': 'yes'}):
    check(f"without it ({env}) the suite runs as before", conftest.suite_command('t.py', env), [sys.executable, '-B', 't.py'])

# The figures: every module counted, by distribution; one coverage cannot analyse adds nothing.
mods = C.modules()
check("every module of the three distributions is in the denominator",
      {s for s, _ in mods} == set(conftest.SOURCES) and len(mods) > 50, True)
sdlc = [p for s, p in mods if s == 'sdlc/src/chuang_sdlc']


def analyse(path):
    if path == sdlc[0]:
        raise RuntimeError('cannot parse')
    return (10, 10) if path in sdlc else (10, 1)


f = C.figures(analyse)
kit = sum(1 for s, _ in mods if s == 'src/chuang_platform_kit')
check("each distribution's statements and missing lines, a module never reached wholly missing",
      (f['by']['chuang-platform-kit'], f['by']['chuang-sdlc']), ((10 * kit, kit), (10 * (len(sdlc) - 1), 10 * (len(sdlc) - 1))))
check("  the module coverage could not analyse is left out", len(f['modules']), len(mods) - 1)
check("  the total is their sum", f['total'], (sum(v[0] for v in f['by'].values()), sum(v[1] for v in f['by'].values())))
check("pct: covered share to one place; nothing to cover is 100", (C.pct(200, 9), C.pct(0, 0)), (95.5, 100.0))

print(f"\n{len(fails)} failure(s)")
sys.exit(1 if fails else 0)
