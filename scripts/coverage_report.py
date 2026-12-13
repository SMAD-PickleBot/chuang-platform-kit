"""The kit's unit coverage, by distribution and by module (SMADPickleBot #3201).

    KIT_COVERAGE=1 python -m pytest -n auto     # every suite under coverage, one data file per suite (tests/conftest.py)
    python scripts/coverage_report.py           # combine them; print the total, each distribution, the 15 worst modules

The denominator is every module of the three distributions (tests/conftest.py SOURCES), imported or not: a module
no suite reaches counts as wholly missing. `--json PATH` also writes the figures for a dashboard. Exit 0 with a
report, 2 when there is no data to combine (the suites were not run under KIT_COVERAGE=1).
"""
import argparse
import glob
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'tests'))
from conftest import SOURCES  # noqa: E402

NAMES = {'src/chuang_platform_kit': 'chuang-platform-kit', 'sdlc/src/chuang_sdlc': 'chuang-sdlc',
         'alerts/src/chuang_alerts': 'chuang-alerts'}


def modules() -> list:
    """Every .py of the three distributions, as (source, path)."""
    out = []
    for s in SOURCES:
        for p in sorted(glob.glob(os.path.join(ROOT, s, '**', '*.py'), recursive=True)):
            out.append((s, p))
    return out


def figures(analyse) -> dict:
    """{'total': (statements, missing), 'by': {name: (statements, missing)}, 'modules': [(path, statements, missing)]}
    from `analyse(path) -> (statements, missing)`, a module that cannot be analysed counting as nothing."""
    by, mods = {}, []
    for s, p in modules():
        try:
            st, miss = analyse(p)
        except Exception:  # noqa: BLE001 - a module coverage cannot parse adds nothing, never fails the report
            continue
        name = NAMES[s]
        a, b = by.get(name, (0, 0))
        by[name] = (a + st, b + miss)
        mods.append((os.path.relpath(p, ROOT).replace(os.sep, '/'), st, miss))
    total = (sum(v[0] for v in by.values()), sum(v[1] for v in by.values()))
    return {'total': total, 'by': by, 'modules': mods}


def pct(st, miss) -> float:
    return round(100.0 * (st - miss) / st, 1) if st else 100.0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--json', help='also write the figures here')
    ap.add_argument('--worst', type=int, default=15)
    a = ap.parse_args(argv)
    import coverage
    data = os.path.join(ROOT, '.coverage')
    if not glob.glob(data + '.*') and not os.path.exists(data):
        print('coverage: no data; run the suites with KIT_COVERAGE=1 first')
        return 2
    cov = coverage.Coverage(data_file=data)
    if glob.glob(data + '.*'):
        cov.combine()
        cov.save()
    cov.load()

    def analyse(path):
        _, statements, _, missing, _ = cov.analysis2(path)
        return len(statements), len(missing)
    f = figures(analyse)
    st, miss = f['total']
    print(f'coverage: {pct(st, miss)}% of {st} statements ({miss} missing)')
    for name, (s, m) in sorted(f['by'].items()):
        print(f'  {name:22} {pct(s, m):5.1f}%  ({s - m}/{s})')
    print(f'the {a.worst} modules missing the most:')
    for path, s, m in sorted(f['modules'], key=lambda r: -r[2])[:a.worst]:
        print(f'  {m:5d} missing of {s:5d}  {path}')
    if a.json:
        with open(a.json, 'w', encoding='utf-8') as out:
            json.dump({'pct': pct(st, miss), 'statements': st, 'missing': miss,
                       'by': {k: {'pct': pct(*v), 'statements': v[0], 'missing': v[1]} for k, v in f['by'].items()}}, out, indent=1)
    return 0


if __name__ == '__main__':
    sys.exit(main())
