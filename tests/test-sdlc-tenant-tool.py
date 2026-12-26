"""chuang_sdlc.tenant_tool: a tenant board's ticket tool (0.79.0; chuang-platform-kit-tickets#207), on stubs of
chuang_sdlc.tickets' functions and fakes of the store and the bus; nothing reaches GitHub or Google.

Pinned (the positive case first): a commit naming a ticket passes, marks its start under the tenant's prefix, moves
the card and starts the detached event run; a refused message starts nothing; `start` marks before it moves and
exits 1 on a card that did not move; `done` marks the move, sets the Release and closes with a signed comment, and
never closes a card that did not move; the commit event carries the tenant; a store or a bus that refuses is a
WARNING and never a failure; an unknown command is the usage and 2.

Run:  python tests/test-sdlc-tenant-tool.py      (prints PASS/FAIL per case and `N failure(s)`)
"""
import os
import sys
import tempfile
import traceback

import bounded

ROOT =os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
sys.path.insert(0, os.path.join(ROOT, 'src'))
sys.path.insert(0, os.path.join(ROOT, 'sdlc', 'src'))

from chuang_sdlc import signature, tenant_tool as TT, tickets as T  # noqa: E402

# A box with no Claude session (a runner) signs with the default alone; set here as Tool.install() sets it, so the
# suite reads the same on a developer's box and on Linux (0.79.0's first run failed on exactly this).
signature.configure(default=('Crew', 'Claude session'))
os.environ.pop('CLAUDE_PID', None)

CFG = {'stages': {'shipyard': 'Shipyard', 'shipped': 'Ship'}, 'labels': {'feature': 'feature'},
       'fields': {'Area': {'options': {'Infra': 'a1'}}}}


class Store:
    def __init__(self, docs=None, broken=False):
        self.docs, self.broken, self.order = dict(docs or {}), broken, []

    def get(self, col, doc):
        if self.broken:
            raise OSError('down')
        return self.docs.get((col, doc))

    def set(self, col, doc, data):
        if self.broken:
            raise OSError('down')
        self.docs[(col, doc)] = data
        self.order.append(('set', col, doc))


class Run:
    def __init__(self):
        self.closed, self.error, self.labels = [], '', []

    def close_issue(self, n, reason, comment):
        self.closed.append((n, reason, comment))
        return True

    def create_label(self, name, color, description):
        self.labels.append(name)
        return True


class Out:
    def __init__(self):
        self.lines = []

    def __call__(self, text, file=None):
        self.lines.append(text)


class Stubs:
    def __init__(self, **fns):
        self.fns, self.saved = fns, {}

    def __enter__(self):
        for k, v in self.fns.items():
            self.saved[k] = getattr(T, k)
            setattr(T, k, v)
        return self

    def __exit__(self, *a):
        for k, v in self.saved.items():
            setattr(T, k, v)


def tool(store=None, run=None, sent=None, **kw):
    return TT.Tool(config=lambda: CFG, tenant='acme', host_project='host-proj', owner='Crew',
                   script=os.path.join(ROOT, 'scripts', 'tickets.py'), run=run or Run(),
                   store=store if store is not None else Store(), token=lambda: 'tok',
                   send=(lambda *a, **k: sent.append((a, k))) if sent is not None else (lambda *a, **k: None), **kw)


def _msgfile(text):
    f = tempfile.NamedTemporaryFile('w', suffix='.txt', delete=False, encoding='utf-8')
    f.write(text)
    f.close()
    return f.name


def test_a_commit_naming_a_ticket_passes_starts_it_and_sends_the_event():
    """the positive case: the message passes, the start is marked under the tenant's prefix before the card moves,
    the card moves, and the detached loe-actual run of the tenant's own script is started"""
    store, spawned, order, out = Store(), [], [], Out()
    t = tool(store=store)
    path = _msgfile('A change\n\n# a comment line\nTicket: #7\n')
    with Stubs(check=lambda m, run=None, cfg=None, owner_rule=True, session_rule=True: (True, 'tickets: #7'),
               start=lambda ns, run=None, cfg=None, eta='': order.append(('move', list(store.order))) or [(n, True) for n in ns]):
        t.after_commit = lambda ns, popen=None: spawned.append(ns)
        code = t.check_file(path, out)
    os.unlink(path)
    assert (code, out.lines, spawned) == (0, ['tickets: #7'], [[7]]), (code, out.lines, spawned)
    assert order == [('move', [('set', 'acme__ticket_starts', '7')])], order   # marked before the move
    assert store.docs[('acme__ticket_starts', '7')]['first_epoch'] == store.docs[('acme__ticket_starts', '7')]['at_epoch']


def test_a_refused_message_starts_nothing():
    """a message chuang-sdlc refuses exits 1, marks no start, moves no card and sends nothing"""
    store, spawned, out = Store(), [], Out()
    t = tool(store=store)
    path = _msgfile('A change\n')
    with Stubs(check=lambda m, run=None, cfg=None, owner_rule=True, session_rule=True: (False, 'refused'),
               start=lambda *a, **k: spawned.append('moved')):
        t.after_commit = lambda ns, popen=None: spawned.append(ns)
        code = t.check_file(path, out)
    os.unlink(path)
    assert (code, store.docs, spawned, out.lines) == (1, {}, [], ['refused']), (code, store.docs, spawned)


def test_the_tools_two_rules_reach_the_check():
    """session_rule and owner_rule are passed through to chuang-sdlc's check as the tool was made"""
    seen = []
    with Stubs(check=lambda m, run=None, cfg=None, owner_rule=True, session_rule=True:
               seen.append((owner_rule, session_rule)) or (True, '')):
        tool().check('x')
        tool(session_rule=True, owner_rule=True).check('x')
    assert seen == [(False, False), (True, True)], seen


def _staged(files, before=None):
    """A real repository whose tool's board releases pyproject.toml and p/plugin.json, `before` committed and `files`
    staged over it: the tool rooted there."""
    root = tempfile.mkdtemp()

    def git(*a):
        bounded.run(['git', '-c', 'user.name=t', '-c', 'user.email=t@example.com', *a], cwd=root, check=True, capture_output=True, timeout=30)

    def write(tree):
        for path, text in tree.items():
            full = os.path.join(root, *path.split('/'))
            os.makedirs(os.path.dirname(full), exist_ok=True)
            with open(full, 'w', encoding='utf-8', newline='\n') as f:
                f.write(text)
        git('add', '-A')
    git('init', '-q')
    write(before or {'pyproject.toml': '[project]\nname = "x"\nversion = "1.0.0"\n', 'p/plugin.json': '{\n  "version": "2.0.0"\n}\n',
                     'other.py': 'a = 1\n'})
    git('commit', '-q', '--no-verify', '-m', 'first')
    write(files)
    t = tool()
    t.root = root
    t.config = lambda: dict(CFG, release={'versions': ['pyproject.toml', 'p/plugin.json']})
    return t


def test_a_released_version_with_no_ticket_is_refused():
    """0.82.0 (#248: "ship kit" shipped nothing, its one commit having said `Ticket: none` with a version bump in it):
    `Ticket: none` on a commit that moves a released version is refused, naming the file; a named ticket passes, and so
    does `Ticket: none` on a commit that moves none, on a board that lists no versions, or where git does not answer"""
    none, named = 'A change\n\nTicket: none (on another board)\n', 'A change\n\nTicket: #7\n'
    bump = {'pyproject.toml': '[project]\nname = "x"\nversion = "1.1.0"\n'}
    with Stubs(check=lambda m, run=None, cfg=None, owner_rule=True, session_rule=True: (True, 'passed')):
        t = _staged(bump)
        ok, line = t.check(none)
        assert not ok and 'moves a released version (pyproject.toml)' in line, line
        assert t.check(named) == (True, 'passed')
        ok, line = _staged({'p/plugin.json': '{\n  "version": "2.1.0"\n}\n'}).check(none)
        assert not ok and '(p/plugin.json)' in line, line
        assert _staged({'other.py': 'version = 2\n'}).check(none) == (True, 'passed')
        assert _staged({'pyproject.toml': '[project]\nname = "y"\nversion = "1.0.0"\n'}).check(none) == (True, 'passed')
        t.config = lambda: CFG
        assert t.check(none) == (True, 'passed')
    t = _staged(bump)

    def no_git(*a, **k):
        raise OSError('no git')
    assert t.moved_versions() == ['pyproject.toml'] and t.moved_versions(run=no_git) == []


def test_start_keeps_the_first_start_and_exits_1_on_a_card_that_did_not_move():
    """a second start keeps first_epoch and moves at_epoch; a card that did not move is said and exits 1"""
    store, out = Store({('acme__ticket_starts', '7'): {'at_epoch': 100, 'first_epoch': 100}}), Out()
    t = tool(store=store)
    t.mark_started([7], now=500)
    assert store.docs[('acme__ticket_starts', '7')] == {'at_epoch': 500, 'first_epoch': 100}
    with Stubs(start=lambda ns, run=None, cfg=None, eta='': [(7, True), (8, False)]):
        code = t.start([7, 8], out)
    assert (code, out.lines) == (1, ['tickets: Shipyard: #7, #8 (not moved)']), (code, out.lines)


def test_done_marks_the_move_sets_the_release_and_closes_signed():
    """done: the move marked first, Release the first eight of the sha, one signed closing comment; a card that did
    not move is not closed"""
    store, run, sets = Store(), Run(), []
    t = tool(store=store, run=run)
    with Stubs(move=lambda ns, st, run=None, cfg=None, back=False: [(7, True), (8, False)],
               item_id=lambda n, run=None, cfg=None: f'I{n}',
               set_field=lambda item, field, value, run=None, cfg=None: sets.append((item, field, value)) or True,
               issue=lambda n, run=None, repo=None: {'state': 'open'}):
        got = t.done([7, 8], release='abcdef1234567', note='It is live.')
    assert got == [(7, True), (8, False)], got
    assert sets == [('I7', 'Release', 'abcdef12')], sets
    assert ('acme__board_moves', '7') in store.docs and ('acme__board_moves', '8') in store.docs
    n, reason, comment = run.closed[0]
    assert (n, reason, len(run.closed)) == (7, 'completed', 1) and comment.startswith('Done in abcdef12. It is live.')
    assert 'Claude session' in comment or 'pipeline' in comment, comment   # signed


def test_the_commit_event_carries_the_tenant_and_goes_to_the_hosts_topic():
    """one ticket.committed with `tenant`, on the host project's topic, the type as an attribute"""
    sent = []
    t = tool(sent=sent)
    with Stubs(loe_event=lambda ns, now=None, lines=None: {'tickets': ns, 'active': {'7': 12}}):
        line = t.publish_committed([7])
    (args, kw), = sent
    assert args[0] == 'desktop-tasks' and kw['project'] == 'host-proj' and kw['attributes'] == {'type': 'ticket.committed'}
    assert args[1]['data']['tenant'] == 'acme' and args[1]['data']['tickets'] == [7], args[1]
    assert line.startswith('tickets: ticket.committed published for #7'), line


def test_a_store_or_a_bus_that_refuses_is_a_warning_never_a_failure():
    """a store that is down writes nothing and counts 0; a bus that refuses is a WARNING line"""
    t = tool(store=Store(broken=True))
    assert t.mark_started([7]) == 0 and t.mark_moved([7]) == 0

    def refuse(*a, **k):
        raise OSError('no route')
    t = TT.Tool(config=lambda: CFG, tenant='acme', host_project='h', owner='Crew', script=__file__, run=Run(),
                store=Store(), token=lambda: 'tok', send=refuse)
    with Stubs(loe_event=lambda ns, now=None, lines=None: {'tickets': ns, 'active': {}}):
        line = t.publish_committed([7])
    assert line.startswith('WARNING: tickets: ticket.committed not published for #7 (OSError'), line


def test_publish_off_spawns_nothing_and_on_starts_the_tenants_own_script():
    """publish False spawns no run; on, the tenant's own script is started with loe-actual and the numbers"""
    spawned = []
    tool(publish=False).after_commit([7], popen=lambda *a, **k: spawned.append(a))
    assert spawned == []
    t = tool()
    t.after_commit([7, 9], popen=lambda cmd, **k: spawned.append((cmd, k.get('cwd'))))
    cmd, cwd = spawned[0]
    assert cmd[1:] == [t.script, 'loe-actual', '#7', '#9'] and cwd == t.root, spawned


def test_labels_and_an_unknown_command():
    """labels makes the kind and area labels; a command the tool does not know is the usage and 2"""
    run, out = Run(), Out()
    t = tool(run=run, usage='USAGE')
    assert t.main(['labels'], out) == 0 and run.labels == ['feature', 'area:infra'], run.labels
    assert t.main(['frobnicate'], out) == 2 and out.lines[-1] == 'USAGE', out.lines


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
