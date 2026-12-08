"""A repository of several distributions released by one ship: what it may do and which tags it cuts (0.79.0;
chuang-platform-kit-tickets#207, step 5).

A repository that holds more than one pip distribution (each its own `pyproject.toml` and tag prefix: `v`, `sdlc-v`,
`alerts-v`) is released from a `dock` branch: main is moved up to the dock's head, never past a head whose tests did
not pass, and each distribution whose version has no tag yet gets one at that head. The author still bumps a
version in the commit that changes a distribution; the release only reads it, so a tag is never cut for a
distribution nobody changed.

Pure and standard library: `plan()` decides from facts its caller read (git, the CI provider), so a suite runs it on
values and a release script is a few lines of git around it.
"""
import re

VERSION_RE = re.compile(r'^version\s*=\s*["\']([^"\']+)["\']', re.M)


def version_of(pyproject_text: str) -> str:
    """The `version = "..."` of a pyproject.toml's text ('' when it names none): the first such line, which is the
    `[project]` table's in every pyproject this reads."""
    m = VERSION_RE.search(pyproject_text or '')
    return m.group(1) if m else ''


def due(dists: dict, versions: dict, tags) -> list:
    """[(distribution, tag)] for every distribution whose current version has no tag yet, in `dists`' order.
    `dists` is name -> tag prefix; `versions` name -> its version; `tags` the tags the repository has. A distribution
    with no version read is left out (its caller says so)."""
    have = set(tags or ())
    return [(name, f'{prefix}{versions[name]}') for name, prefix in dists.items()
            if versions.get(name) and f'{prefix}{versions[name]}' not in have]


def plan(head: str, main: str, main_is_ancestor: bool, tests_passed, dists: dict, versions: dict, tags) -> dict:
    """What one release does: {'ok', 'push_main', 'tags': [(distribution, tag)], 'lines': [...]}.

    - `head` is the dock's head and `main` main's. Equal heads move nothing; tags still due are cut at that head.
    - main must be an ancestor of the dock's head (a fast-forward): a dock that does not hold main is refused, since
      moving main there would drop commits.
    - `tests_passed` is True, False or None (not read): only True releases a head main does not hold yet.
    - a distribution with no version read refuses the release, so a tag is never silently skipped."""
    lines, unread = [], [n for n in dists if not versions.get(n)]
    if unread:
        return {'ok': False, 'push_main': False, 'tags': [],
                'lines': [f'refused: no version read for {", ".join(unread)}']}
    moving = head != main
    if moving and not main_is_ancestor:
        return {'ok': False, 'push_main': False, 'tags': [],
                'lines': [f'refused: the dock ({head[:7]}) does not hold main ({main[:7]}); rebase the dock onto main']}
    if moving and tests_passed is not True:
        why = 'failed' if tests_passed is False else 'have no passing run on record'
        return {'ok': False, 'push_main': False, 'tags': [],
                'lines': [f"refused: the tests of the dock's head {head[:7]} {why}"]}
    new = due(dists, versions, tags)
    lines.append(f'main moves {main[:7]} -> {head[:7]}' if moving else f'main is already at {head[:7]}: nothing to move')
    lines += [f'tag {tag} ({name} {versions[name]})' for name, tag in new] or ['no tag due: every version is tagged']
    return {'ok': True, 'push_main': moving, 'tags': new, 'lines': lines}
