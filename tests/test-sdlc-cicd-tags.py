"""chuang_sdlc.cicd.tags: what one release of a many-distribution repository may do (0.79.0; kit-tickets#207).

Pinned (the positive case first): a dock ahead of main with passing tests moves main and cuts a tag only for the
distribution whose version has none; equal heads move nothing and still cut a due tag; a dock that does not hold
main, tests that failed or were not read, and a version that could not be read each refuse and cut nothing.

Run:  python tests/test-sdlc-cicd-tags.py      (prints PASS/FAIL per case and `N failure(s)`)
"""
import os
import sys
import traceback

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
sys.path.insert(0, os.path.join(ROOT, 'sdlc', 'src'))

from chuang_sdlc.cicd import tags as G  # noqa: E402

DISTS = {'kit': 'v', 'sdlc': 'sdlc-v', 'alerts': 'alerts-v'}
VERSIONS = {'kit': '0.64.0', 'sdlc': '0.79.0', 'alerts': '0.5.2'}
TAGS = ['v0.64.0', 'v0.63.1', 'sdlc-v0.78.0', 'alerts-v0.5.2']
HEAD, MAIN = 'a' * 40, 'b' * 40


def test_a_dock_ahead_with_passing_tests_moves_main_and_tags_what_changed():
    """the positive case: main moves to the dock's head and only sdlc, whose version has no tag, is tagged"""
    got = G.plan(HEAD, MAIN, True, True, DISTS, VERSIONS, TAGS)
    assert got == {'ok': True, 'push_main': True, 'tags': [('sdlc', 'sdlc-v0.79.0')],
                   'lines': ['main moves bbbbbbb -> aaaaaaa', 'tag sdlc-v0.79.0 (sdlc 0.79.0)']}, got


def test_equal_heads_move_nothing_and_still_cut_a_due_tag():
    """main already at the dock's head: nothing moves, the tests are not asked for, a due tag is cut; none due says so"""
    got = G.plan(HEAD, HEAD, False, None, DISTS, VERSIONS, TAGS)
    assert (got['ok'], got['push_main'], got['tags']) == (True, False, [('sdlc', 'sdlc-v0.79.0')]), got
    none = G.plan(HEAD, HEAD, False, None, DISTS, VERSIONS, TAGS + ['sdlc-v0.79.0'])
    assert none['tags'] == [] and none['lines'][-1] == 'no tag due: every version is tagged', none


def test_a_dock_that_does_not_hold_main_is_refused():
    """a dock main is not an ancestor of would drop main's commits: refused, nothing pushed or tagged"""
    got = G.plan(HEAD, MAIN, False, True, DISTS, VERSIONS, TAGS)
    assert (got['ok'], got['push_main'], got['tags']) == (False, False, []) and 'does not hold main' in got['lines'][0], got


def test_failed_or_unread_tests_refuse_a_head_main_lacks():
    """only a passing run releases a new head: failed tests and tests never read both refuse, each in its own words"""
    failed = G.plan(HEAD, MAIN, True, False, DISTS, VERSIONS, TAGS)
    unread = G.plan(HEAD, MAIN, True, None, DISTS, VERSIONS, TAGS)
    assert not failed['ok'] and failed['lines'][0].endswith('failed'), failed
    assert not unread['ok'] and unread['lines'][0].endswith('have no passing run on record'), unread


def test_a_version_that_could_not_be_read_refuses_the_release():
    """a distribution with no version read is named and nothing is released, so no tag is silently skipped"""
    got = G.plan(HEAD, MAIN, True, True, DISTS, dict(VERSIONS, alerts=''), TAGS)
    assert got == {'ok': False, 'push_main': False, 'tags': [], 'lines': ['refused: no version read for alerts']}, got


def test_a_version_is_read_from_a_pyprojects_text():
    """version_of reads the first `version = "..."` line, single or double quoted; '' when there is none"""
    assert G.version_of('[project]\nname = "x"\nversion = "1.2.3"\n') == '1.2.3'
    assert G.version_of("[project]\nversion='0.5.0'\n[tool.x]\nversion = \"9\"\n") == '0.5.0'
    assert G.version_of('[project]\nname = "x"\n') == '' and G.version_of('') == ''


def main():
    failures = 0
    for name, fn in sorted(globals().items()):
        if not name.startswith('test_'):
            continue
        try:
            fn()
            print(f'  PASS  {(fn.__doc__ or name).splitlines()[0]}')
        except Exception:   # noqa: BLE001
            failures += 1
            print(f'  FAIL  {(fn.__doc__ or name).splitlines()[0]}')
            traceback.print_exc()
    print(f'\n{failures} failure(s)')
    return 1 if failures else 0


if __name__ == '__main__':
    sys.exit(main())
