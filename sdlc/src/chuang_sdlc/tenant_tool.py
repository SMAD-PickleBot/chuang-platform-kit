"""A tenant board's ticket tool, the one copy (0.79.0; chuang-platform-kit-tickets#207).

A project whose board is served by another project's autopilot (a *tenant*: its push decider, its record store, its
bus) needs a small command-line tool of its own: the commit-msg hook's check, `start`, `done`, `new`, `labels`, and
the three things the autopilot is fed (the start mark, the move mark, the commit event). The first tenant wrote all
of that in its own `scripts/tickets.py`, 280 lines; a second tenant would have copied it. This module is that file
with the project's names taken out, so a tenant's tool is:

    from chuang_sdlc import tenant_tool
    TOOL = tenant_tool.Tool(config=load_my_board, tenant='mykey', host_project='the-autopilots-project',
                            owner='My Session', script=__file__)
    if __name__ == '__main__':
        sys.exit(TOOL.main())

    new KIND "Title" --area A --priority P1-P4 --loe 2h --reuse "..." --body TEXT|--body-file PATH [--owner N] [--new]
    start N [N ...]                    a session picks them up: the Shipyard, Building (forward only)
    status | eta | light | triage      chuang_sdlc.cli's, the same for every board
    done #N [...] [--release SHA] [--note TEXT]    to Ship and closed, the commit as its Release
    check MSGFILE                      the commit-msg hook: 0 passes, 1 refuses with why
    loe-actual #N [...]                one ticket.committed for the autopilot (the hook's detached run)
    labels                             the kind and area labels made on the repository, once

What the autopilot is fed, all best effort and none ever stopping a move or a commit:
- `<tenant>__ticket_starts/<n>` {at_epoch, first_epoch} before a start's move, so a card the session moves itself
  sends it no wake letter, and the Actual has its first start;
- `<tenant>__board_moves/<n>` {at_epoch} before `done`'s move, so a move into Ship that lands before the issue is
  closed is not taken for a hand drag and put back;
- one `ticket.committed` {tickets, at, key, active, delegated, tenant} on the host project's topic, from a detached
  run, so the commit never waits.
The record store and the bus are the host project's, reached with the developer's own Google sign-in.
"""
import os
import re
import subprocess
import sys
import time

from . import board as _board
from . import cli as _cli
from . import signature as _signature
from . import tickets as T

NO_TICKET = ('tickets: refused, this commit names no ticket. Add a trailer `Ticket: #N` for the issue it works on '
             '(`python scripts/tickets.py new ...` files one), or `Ticket: none (why)` for a commit no work item owns.')
UNSHIPPED = ('tickets: refused, this commit moves a released version ({files}) and says `Ticket: none`. This board ships '
             'by ticket, so it would never ship: file its ticket here (`python scripts/tickets.py new ...`), name it as '
             '`Ticket: #N`, and put another board\'s ticket in the body.')
VERSION_LINE = re.compile(r'^\+\s*"?version"?\s*[=:]', re.M)   # a pyproject.toml's or a plugin.json's, added by a staged diff


def _numbers(args) -> list:
    return [int(a.lstrip('#')) for a in args if a.lstrip('#').isdigit()]


class Tool:
    """One tenant board's ticket tool. `config` answers the board's config (a dict); `tenant` is its key in the
    autopilot's registry, the prefix of its records; `host_project` the Google Cloud project holding the autopilot's
    record store and `topic`; `owner` the session name tickets default to; `script` the tenant's tool's own path, which
    the commit hook's detached run starts. `session_rule` and `owner_rule` are chuang_sdlc.tickets.check's;
    `calibrate` whether a filing's estimate is scaled (False while the tenant keeps no record store of its own);
    `publish` False stops the commit hook publishing. `run`, `store`, `token` and `send` are a suite's seams."""

    def __init__(self, *, config, tenant: str, host_project: str, owner: str, script: str, topic: str = 'desktop-tasks',
                 default_area: str = 'Infra', session_rule: bool = False, owner_rule: bool = False,
                 calibrate: bool = False, publish: bool = True, card_fields: dict = None, usage: str = '',
                 run=None, store=None, token=None, send=None):
        self.config, self.tenant, self.host_project, self.owner = config, tenant, host_project, owner
        self.script, self.root = os.path.abspath(script), os.path.dirname(os.path.dirname(os.path.abspath(script)))
        self.topic, self.default_area = topic, default_area
        self.session_rule, self.owner_rule, self.calibrate, self.publish = session_rule, owner_rule, calibrate, publish
        self.card_fields, self.usage = card_fields or {}, usage or __doc__
        self._run, self._store, self._token, self._send = run, store, token, send
        self.starts, self.moves = f'{tenant}__ticket_starts', f'{tenant}__board_moves'

    # ---- the wiring -------------------------------------------------------------------------------------------------

    def run(self):
        """The board's GitHub client, made once (chuang_sdlc.tickets.Client over the kit's token)."""
        if self._run is None:
            from chuang_platform_kit import github
            self._run = T.Client(tok=github.token, cfg=self.config)
        return self._run

    def install(self) -> 'Tool':
        """chuang_sdlc.tickets and its signature told this board once: its config, its client, its people (the owner
        as triager, default owner and captain), no record store. Returns the tool, so a module can say
        `TOOL = Tool(...).install()`."""
        _signature.configure(default=(self.owner, 'Claude session'))
        T.configure(board=self.config, runner=self.run, store=lambda: None,
                    people={'triager': self.owner, 'default_owner': self.owner, 'captain': self.owner},
                    default_area=self.default_area, card_fields=self.card_fields,
                    start_hint='python scripts/tickets.py start N', words={'NO_TICKET': NO_TICKET})
        return self

    def token(self) -> str:
        """The developer's own Google sign-in, never a service account from the environment."""
        if self._token is not None:
            return self._token()
        from chuang_platform_kit import google_auth
        return google_auth.access_token(env={})

    def store(self):
        """The autopilot's record store in the host project, on `token()`."""
        if self._store is not None:
            return self._store
        from chuang_platform_kit import firestore
        return firestore.client(self.host_project, token=self.token())

    # ---- what the autopilot is fed ----------------------------------------------------------------------------------

    def mark_started(self, numbers, now=None) -> int:
        """`<tenant>__ticket_starts/<n>` {at_epoch, first_epoch} for the tickets just started: at_epoch moves with
        every start, first_epoch is kept from the first. Written before the card moves. Best effort; the count."""
        at = int(now if now is not None else time.time())
        try:
            store = self.store()
            for n in numbers:
                first = (store.get(self.starts, str(n)) or {}).get('first_epoch') or at
                store.set(self.starts, str(n), {'at_epoch': at, 'first_epoch': first})
            return len(numbers)
        except Exception as e:   # noqa: BLE001 - no sign-in or the store unreachable
            print(f'WARNING: tickets: start not recorded for the autopilot ({type(e).__name__})', file=sys.stderr)
            return 0

    def mark_moved(self, numbers, now=None) -> int:
        """`<tenant>__board_moves/<n>` {at_epoch}: the pipeline's own mark on a move this tool is about to make, which
        the board's guard lets stand (moves.pipeline_marked). Best effort; the count."""
        at = int(now if now is not None else time.time())
        try:
            store = self.store()
            for n in numbers:
                store.set(self.moves, str(n), {'at_epoch': at})
            return len(numbers)
        except Exception as e:   # noqa: BLE001
            print(f'WARNING: tickets: move not marked for the board ({type(e).__name__})', file=sys.stderr)
            return 0

    def committed_event(self, numbers, now=None, lines=None) -> dict:
        """One commit's ticket.committed: tickets.loe_event plus `tenant`, so the autopilot records it against this
        board, never against another board's ticket of the same number."""
        return {**T.loe_event(numbers, now, lines), 'tenant': self.tenant}

    def publish_committed(self, numbers, now=None, lines=None) -> str:
        """The detached `loe-actual` run of a commit naming tickets: one ticket.committed on the host's topic, in the
        kit's envelope with the type as an attribute. The line to print; a refused publish is a WARNING line."""
        from . import loe
        data = self.committed_event(numbers, now, lines)
        names = ', '.join(f'#{n}' for n in data['tickets'])
        try:
            from chuang_platform_kit import pubsub
            event = pubsub.envelope(loe.EVENT, data, source=f'{self.tenant} scripts/tickets.py loe-actual')
            if self._send is not None:
                self._send(self.topic, event, project=self.host_project, attributes={'type': loe.EVENT})
            else:
                pubsub.publish(self.topic, event, project=self.host_project, attributes={'type': loe.EVENT},
                               token=self.token())
            return f"tickets: {loe.EVENT} published for {names} (working minutes {data['active']})"
        except Exception as e:   # noqa: BLE001 - a refusal or the network
            return f'WARNING: tickets: {loe.EVENT} not published for {names} ({type(e).__name__}: {str(e)[:120]})'

    def after_commit(self, numbers, popen=subprocess.Popen) -> None:
        """After the check passes a commit naming tickets: the event published by a detached `loe-actual` run of the
        tenant's own script, hidden, so the commit never waits. A failed spawn is ignored; nothing while `publish`
        is off."""
        if not self.publish:
            return
        detach = ({'creationflags': getattr(subprocess, 'CREATE_NO_WINDOW', 0x08000000)
                   | getattr(subprocess, 'CREATE_NEW_PROCESS_GROUP', 0)}
                  if os.name == 'nt' else {'start_new_session': True})
        try:
            popen([sys.executable, self.script, 'loe-actual', *[f'#{n}' for n in numbers]], stdout=subprocess.DEVNULL,
                  stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL, cwd=self.root, **detach)
        except Exception:   # noqa: BLE001 - nothing here may stop a commit
            pass

    # ---- the commands -----------------------------------------------------------------------------------------------

    def check(self, message: str) -> tuple:
        """(ok, line) for a commit message, by tickets.check on this board with the tool's two rules; then a commit
        that says `Ticket: none (why)` while it moves a version this board releases (moved_versions) is refused, since
        the board ships by ticket and nothing would ever ship it (0.82.0, chuang-platform-kit-tickets #248)."""
        ok, line = T.check(message, self.run(), self.config(), owner_rule=self.owner_rule, session_rule=self.session_rule)
        numbers, reason = _board.ticket_trailers(message)
        if ok and reason and not numbers:
            moved = self.moved_versions()
            if moved:
                return False, UNSHIPPED.format(files=', '.join(moved))
        return ok, line

    def moved_versions(self, run=subprocess.run) -> list:
        """The files of the board config's `release.versions` whose version line the staged commit adds or changes; []
        for a board that names none, or when git does not answer (a check that cannot run never stops a commit)."""
        moved = []
        for path in ((self.config() or {}).get('release') or {}).get('versions') or []:
            try:
                got = run(['git', 'diff', '--cached', '--no-color', '--no-ext-diff', '-U0', '--', path], capture_output=True, text=True,
                          encoding='utf-8', errors='replace', cwd=self.root, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
            except OSError:
                return []
            if got.returncode == 0 and VERSION_LINE.search(got.stdout or ''):
                moved.append(path)
        return moved

    def check_file(self, path: str, out=print) -> int:
        """The commit-msg hook: the message checked, and for one that passes naming tickets, each started (the
        Shipyard, never a step back) and the commit event sent by a detached run. 0 passes, 1 refuses."""
        with open(path, encoding='utf-8', errors='replace') as f:
            message = '\n'.join(ln for ln in f.read().splitlines() if not ln.startswith('#'))
        ok, line = self.check(message)
        if line:
            out(line, file=sys.stdout if ok else sys.stderr)
        numbers = _board.ticket_numbers(message) if ok and 'not checked' not in line else []
        if numbers:
            self.mark_started(numbers)
            late = [f'#{n}' for n, moved in T.start(numbers, self.run(), self.config()) if not moved]
            if late:
                out(f'tickets: {", ".join(late)} not moved to {T.stage("shipyard", self.config())}; '
                    'run python scripts/tickets.py start')
            self.after_commit(numbers)
        return 0 if ok else 1

    def start(self, numbers, out=print) -> int:
        """`start N ...`: the start marked, then the cards to the Shipyard; 1 when any did not move."""
        self.mark_started(numbers)   # before the move: its event reaches the autopilot within seconds
        moved = T.start(numbers, self.run(), self.config())
        out(f'tickets: {T.stage("shipyard", self.config())}: '
            + ', '.join(f'#{n}{"" if ok else " (not moved)"}' for n, ok in moved))
        return 0 if all(ok for _, ok in moved) else 1

    def done(self, numbers, release: str = '', note: str = '') -> list:
        """These tickets to Ship and closed: the move marked first, the column and its Light, the commit as the
        Release, then the issue closed with one signed comment. [(number, ok)]; a ticket whose card did not move is
        not closed."""
        run, cfg, out = self.run(), self.config(), []
        self.mark_moved(numbers)
        for n, moved in T.move(numbers, 'shipped', run, cfg):
            if not moved:
                out.append((n, False))
                continue
            if release:
                item = T.item_id(n, run, cfg)
                if item:
                    T.set_field(item, 'Release', release[:8], run, cfg)
            got = T.issue(n, run)
            said = _signature.sign(' '.join(p for p in (f'Done in {release[:8]}.' if release else 'Done.',
                                                        note.strip()) if p))
            out.append((n, bool(got) and (got['state'] != 'open' or bool(run.close_issue(n, 'completed', said)))))
        return out

    def make_labels(self) -> list:
        """The repository's kind labels (config `labels`) and one `area:<area>` label an Area, made where missing."""
        run, cfg = self.run(), self.config()
        made = [name for name in cfg['labels'].values() if run.create_label(name, 'ededed', 'A ticket of this kind')]
        made += [T.area_label(a) for a in cfg['fields']['Area']['options']
                 if run.create_label(T.area_label(a), 'c5def5', f'Project Area: {a}')]
        return made

    def new(self, argv) -> int:
        """`new`, by tickets.file_new: its guards (Area, Priority, the open-issue sweep, the estimate, the reuse
        line), then the filing; the estimate scaled only when the tool calibrates."""
        return T.file_new(argv, self.config(), body_of=lambda a: T.calibrated_body(a, calibrate=self.calibrate),
                          default_owner=self.owner, failed=lambda: self.run().error)

    def main(self, argv=None, out=print) -> int:
        """The command line; 2 with the usage for a command it does not know."""
        argv = sys.argv[1:] if argv is None else argv
        cmd = argv[:1]
        if cmd and cmd[0] in _cli.COMMANDS:
            return _cli.dispatch(argv, self.run(), self.config(), mark=self.mark_started)
        if cmd == ['check'] and len(argv) == 2:
            return self.check_file(argv[1], out)
        if cmd == ['loe-actual'] and _numbers(argv[1:]):
            out(self.publish_committed(_numbers(argv[1:])))
            return 0
        if cmd == ['new'] and len(argv) >= 3:
            return self.new(argv)
        if cmd == ['start'] and _numbers(argv[1:]):
            return self.start(_numbers(argv[1:]), out)
        if cmd == ['done'] and _numbers(argv[1:]):
            flags = [a for f in ('--release', '--note') for a in (f, T._opt(argv, f)) if f in argv]
            closed = self.done(_numbers([a for a in argv[1:] if a not in flags]), T._opt(argv, '--release'),
                               T._opt(argv, '--note'))
            out(f'tickets: {T.stage("shipped", self.config())}: '
                + ', '.join(f'#{n}{"" if ok else " (not closed)"}' for n, ok in closed))
            return 0 if all(ok for _, ok in closed) else 1
        if cmd == ['labels']:
            made = self.make_labels()
            out('tickets: labels made: ' + (', '.join(made) or 'none (GitHub refused, or each exists)'))
            return 0
        out(self.usage, file=sys.stderr)
        return 2
