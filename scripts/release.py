#!/usr/bin/env python3
"""The kit's release: main moved up to the dock's head, and a tag cut for each distribution whose version has none
(chuang-platform-kit-tickets#207, step 5).

    python scripts/release.py            # release
    python scripts/release.py --dry-run  # say what a release would do; push nothing

Run by .github/workflows/release.yml, which the kit's board starts when its SHIP card is dragged to Ship; by hand it
needs GITHUB_TOKEN (or GH_TOKEN) and GITHUB_REPOSITORY for the one read of the dock's Tests run.

The rules are chuang_sdlc.cicd.tags.plan's: main only ever fast-forwards, a head main does not hold is released only
when its own Tests run passed, and a tag is cut only for a distribution whose pyproject version has no tag yet. This
file is the git and the one API read around them. Exit 1 on a refusal, with why.
"""
import json
import os
import subprocess
import sys
import urllib.error
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'sdlc', 'src'))

from chuang_sdlc.cicd import tags  # noqa: E402

# distribution -> (its pyproject, its tag prefix); a host pins each by its tag
DISTS = {'chuang-platform-kit': ('pyproject.toml', 'v'), 'chuang-sdlc': ('sdlc/pyproject.toml', 'sdlc-v'),
         'chuang-alerts': ('alerts/pyproject.toml', 'alerts-v'),
         'chuang-app-pipeline': ('app-pipeline/pyproject.toml', 'app-v')}
TESTS_WORKFLOW = '.github/workflows/tests.yml'


def git(*args, check=True) -> str:
    """git's stdout, stripped; RuntimeError with its stderr when `check` and it failed."""
    p = subprocess.run(['git', *args], cwd=ROOT, capture_output=True, text=True, encoding='utf-8', errors='replace')
    if check and p.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)}: {(p.stderr or '').strip()[:300]}")
    return (p.stdout or '').strip()


def tests_passed(sha: str, env=None, opener=None):
    """True when a Tests run of `sha` passed, False when its newest finished run did not, None when none is on
    record or GitHub could not be read (said on stderr)."""
    env = os.environ if env is None else env
    token, repo = env.get('GITHUB_TOKEN') or env.get('GH_TOKEN') or '', env.get('GITHUB_REPOSITORY') or ''
    if not (token and repo):
        print('release: no GITHUB_TOKEN or GITHUB_REPOSITORY, so the Tests run cannot be read', file=sys.stderr)
        return None
    req = urllib.request.Request(f'https://api.github.com/repos/{repo}/actions/runs?head_sha={sha}&per_page=50',
                                 headers={'Authorization': f'Bearer {token}', 'Accept': 'application/vnd.github+json'})
    try:
        with (opener or urllib.request.urlopen)(req, timeout=20) as r:
            runs = json.loads(r.read().decode('utf-8')).get('workflow_runs') or []
    except (urllib.error.URLError, OSError, ValueError) as e:
        print(f'release: the Tests run could not be read ({type(e).__name__})', file=sys.stderr)
        return None
    done = [r for r in runs if r.get('path') == TESTS_WORKFLOW and r.get('status') == 'completed']
    if not done:
        return None
    if any(r.get('conclusion') == 'success' for r in done):
        return True
    return False


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    dry = '--dry-run' in argv
    git('fetch', '--quiet', '--tags', 'origin')
    main_sha = git('rev-parse', 'origin/main')
    head = git('rev-parse', '--verify', '--quiet', 'origin/dock', check=False) or main_sha   # no dock yet: main's head
    ancestor = subprocess.run(['git', 'merge-base', '--is-ancestor', main_sha, head], cwd=ROOT).returncode == 0
    versions = {name: tags.version_of(git('show', f'{head}:{path}', check=False)) for name, (path, _) in DISTS.items()}
    have = git('tag', '--list').splitlines()
    got = tags.plan(head, main_sha, ancestor, tests_passed(head) if head != main_sha else None,
                    {name: prefix for name, (_, prefix) in DISTS.items()}, versions, have)
    for line in got['lines']:
        print(f'release: {line}')
    if not got['ok']:
        return 1
    if dry:
        print('release: dry run, nothing pushed')
        return 0
    if got['push_main']:
        git('push', 'origin', f'{head}:refs/heads/main')
        print(f'release: main pushed at {head[:7]}')
    for _name, tag in got['tags']:
        git('tag', tag, head)
        git('push', 'origin', f'refs/tags/{tag}')
        print(f'release: {tag} pushed')
    return 0


if __name__ == '__main__':
    sys.exit(main())
