#!/usr/bin/env python3
"""The Stop hook: a turn's last reply must open with the Pacific clock stamp (Gene, 10/13/26 5:49 AM PT: "build
stop hook to put in time stamp, make sure it doesn't add overhead to prompt response").

A hook cannot edit what a session wrote; it can only stop the turn from ending. So when the turn's final text
does not start with `mm/dd/yy h:mm AM|PM` (`10/17/26 5:21 AM PT`, the form since 10/17/26, required since 1.2.0;
the clock hook hands every prompt and tool result the date and the time), or end with it, this answers
{"decision": "block"} with the clock now, and the session adds one stamped line. Since 1.13.0 both stamps also name the
ticket the turn works on, by its full linked name (TICKET_LINK), or `ticket: none`. Only the final message of a
turn is checked: the one Gene reads on his phone when the turn ends, and the one replies to a background
agent or a peer message used to miss (no prompt fires there).

Cost: it runs once per turn, after the reply is written, never on a prompt or a tool call; it reads only the
transcript's tail (the last 256 KB). Its stamp and evidence checks never block twice in a row (`stop_hook_active`),
never on a turn with no text, and any error exits 0: a broken hook must never trap a session. The do-now gate alone
may hold a continued turn (1.41.0), under its own bound.
"""
import json
import os
import re
import sys
from datetime import datetime, timedelta, timezone

# The date leads the time, opening and closing (Gene, 10/17/26 5:21 AM PT: "add date too mm/dd/yy"; 5:56 AM, a closing
# "— 5:54 AM PT" passed 1.1.0, which took the date as optional: "still old hook. Why?"). Required since 1.2.0.
DATE_TIME = r'\d{1,2}/\d{1,2}/\d{2,4}\s+\d{1,2}:\d{2}\s?(AM|PM|am|pm)\b'
STAMP = re.compile(r'^\s*(\*\*)?' + DATE_TIME)
END_STAMP = re.compile(r'(?<![\d/])' + DATE_TIME)
# The ticket the turn works on, after the stamp's PT on the same line (1.13.0; Gene, 10/31/26 11:45 AM PT: "aside from
# the time stamp, also write the ticket # you're working on - if none, then say ticket: none"), opening and closing. Any
# separator but a letter or a digit. Since 1.53.0 by its full name as a link, never a bare #N (chuang-platform-kit-tickets
# #244; Gene, 12/25/26 11:24 PM PT: "be consistent, always write out the fully qualified ticket name and link"): the name
# and the address say the same repository and number, and several are separated by commas (in_full).
TICKET = r'\s*(?:PT\b)?[^\w#\n]*(?i:ticket):\s*(?P<named>[^\n]*)'
STAMP_TICKET = re.compile(r'^\s*(\*\*)?' + DATE_TIME + TICKET)
END_TICKET = re.compile(r'(?<![\d/])' + DATE_TIME + TICKET)
LINKED = re.compile(r'\[([\w.-]+/[\w.-]+)#(\d+)\]\(https://github\.com/\1/(?:issues|pull)/\2\)')
TICKET_LINK = '[OWNER/REPO#N](https://github.com/OWNER/REPO/issues/N)'
TICKET_FORM = f'mm/dd/yy h:mm AM PT · ticket: {TICKET_LINK}'
TAIL = 256 * 1024


def pacific_now(now=None):
    """The Pacific wall clock from UTC by the US DST rule (no zone database needed on Windows)."""
    now = now or datetime.now(timezone.utc)  # utc-ok: converted to Pacific below
    y = now.year
    # DST: 2nd Sunday of March 2:00 local (10:00 UTC) to 1st Sunday of November 2:00 local (09:00 UTC).
    march = datetime(y, 3, 8, 10, tzinfo=timezone.utc)
    start = march + timedelta(days=(6 - march.weekday()) % 7)
    nov = datetime(y, 11, 1, 9, tzinfo=timezone.utc)
    end = nov + timedelta(days=(6 - nov.weekday()) % 7)
    return now + timedelta(hours=-7 if start <= now < end else -8)


def last_reply(lines):
    """The text of the last assistant message that has text, from transcript JSONL lines (newest last)."""
    for line in reversed(lines):
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        if entry.get('type') == 'user' and not entry.get('isMeta') and _is_prompt(entry):
            return None   # the turn's prompt came after any reply: this turn wrote no text
        if entry.get('type') != 'assistant':
            continue
        content = (entry.get('message') or {}).get('content') or []
        texts = [c.get('text', '') for c in content if isinstance(c, dict) and c.get('type') == 'text']
        if any(t.strip() for t in texts):
            return next(t for t in texts if t.strip())
    return None


def _is_prompt(entry):
    """A user entry that is a typed prompt, not a tool result."""
    content = (entry.get('message') or {}).get('content')
    if isinstance(content, str):
        return True
    return isinstance(content, list) and any(isinstance(c, dict) and c.get('type') == 'text' for c in content)


def decide(event, read_tail, now=None):
    """The hook's JSON answer, or None to let the turn end."""
    if event.get('stop_hook_active'):
        # The stamp and the evidence never hold twice running. The do-now gate may (1.41.0, SMADPickleBot #2066): a
        # session with work to do that answered a hold with one small act used to end its turn here; its own bound
        # (a hold answered with no tool call is let go) keeps it from trapping one.
        return do_now(event)
    reply = last_reply(read_tail(event.get('transcript_path') or ''))
    if not reply:
        return None
    lines = read_tail(event.get('transcript_path') or '')
    opens, closes = bool(STAMP.match(reply)), ends_stamped(reply)
    t = pacific_now(now)
    stamp = f"{t.month}/{t.day}/{t:%y} " + t.strftime('%I:%M %p').lstrip('0')
    if opens and closes:
        given = clock_given(lines)
        wrong = [s for s in stamps_of(reply) if given and minute_of(s) != given]
        if wrong:
            had = f'{given.month}/{given.day}/{given:%y} ' + given.strftime('%I:%M %p').lstrip('0')
            return {'decision': 'block',
                    'reason': f'Your reply is stamped {wrong[0]} but the latest clock reading you had was {had}. Send one '
                              f'short line, "— {stamp} PT · ticket: {TICKET_LINK}", saying the reply above is complete and what its '
                              f'stamp should have been (do not repeat it). A stamp is copied from the latest "Pacific '
                              f'clock:" hook line exactly, never estimated, not by a minute (Gene, 12/24/26: "Time stamp '
                              f'is THE MOST IMPORTANT THING in software development").'}
        off = None if given else drift(reply, t)   # held to the time now only when no reading was found
        if off is None:
            missing = [where for where, ok in zip(('opening', 'closing'), names_ticket(reply)) if not ok]
            if missing:
                return {'decision': 'block',
                        'reason': f'Your reply\'s {" and ".join(missing)} stamp names no ticket in full. Send one short line, '
                                  f'"— {stamp} PT · ticket: {TICKET_LINK}" (the ticket this turn works on, OWNER/REPO the '
                                  f'repository the ticket itself is in; several separated by commas; or "ticket: none" '
                                  f'when no ticket owns it), saying the reply above is complete (do not '
                                  f'repeat it). Every stamp, opening and closing, is "{TICKET_FORM}", never a bare #N '
                                  f'(Gene, 12/25/26: "be consistent, always write out the fully qualified ticket name and '
                                  f'link").'}
            return (evidence(reply, lines, event.get('cwd'))
                    or do_now(event))
        return {'decision': 'block',
                'reason': f'Your reply\'s stamp is {abs(off)} minute(s) {"ahead of" if off > 0 else "behind"} the clock: it is '
                          f'{stamp} PT now. Send one short line, "— {stamp} PT · ticket: {TICKET_LINK}", saying the reply above is '
                          f'complete (do not repeat it). A stamp is copied from the latest "Pacific clock:" hook line, never '
                          f'advanced or carried by felt time (Gene, 10/20/26: "Your time stamp is drifting badly from my iOS '
                          f'time").'}
    where = 'open' if not opens else 'close'
    return {'decision': 'block',
            'reason': f'Your reply did not {where} with the Pacific clock stamp. Send one short line, "— {stamp} PT · '
                      f'ticket: {TICKET_LINK}", saying the reply above is complete (do not repeat it). Every final reply opens with '
                      f'the stamp, the date and the time, and closes with "— {TICKET_FORM}" on its last line (Gene, '
                      f'10/14/26: on the phone a long reply opens scrolled to its end, so the opening stamp is off screen; '
                      f'10/17/26: the date too; 10/31/26: the ticket too, or "ticket: none").'}


def evidence(reply, lines, cwd=None, names=None):
    """Once the stamp is right, evidence-gate.py's check (1.10.0; Gene, 10/29/26): an attribution of work to a session
    with no git log this turn, or a production claim with nothing read this turn, is held. Loaded from this file's own
    folder, so boot.sh's newest version brings both; any failure lets the reply through."""
    try:
        import importlib.util
        spec = importlib.util.spec_from_file_location('evidence_gate', os.path.join(os.path.dirname(os.path.abspath(__file__)), 'evidence-gate.py'))
        gate = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(gate)
        return gate.check(reply, lines, gate.session_names(cwd) if names is None else names)
    except Exception:  # noqa: BLE001 - never trap a session
        return None


# The promise gate (1.30.0 to 1.32.1, promise-gate.py) is gone since 1.33.0 (SMADPickleBot #1827; Gene, 11/18/26 11:04 AM
# PT: "get rid of all empty-promise hooks with haiku"): the session's next ticket comes to it as a letter from the
# project's dock push instead, which starts its next turn.


def do_now(event):
    """Once the stamp and the evidence are right, do-now-gate.py's check (1.37.0, SMADPickleBot #1917): a ticket the
    session's project handed it to do now has a tool call before the turn ends, and since 1.41.0 (#2066) a session
    whose project says it has a card to work does not end its turn idle. It reads the activity log and the project's
    own answer, never the reply's words. A helper's Stop (an event naming agent_id) is never the session's. Loaded from this
    file's own folder, as evidence(); any failure lets the turn end."""
    try:
        if event.get('agent_id'):
            return None
        import importlib.util
        spec = importlib.util.spec_from_file_location('do_now_gate', os.path.join(os.path.dirname(os.path.abspath(__file__)), 'do-now-gate.py'))
        gate = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(gate)
        # The turn's own transcript too (1.40.0, SMADPickleBot #1929): the log can lag a change of ticket by a call or two.
        return gate.check(event.get('session_id') or '', transcript=str(event.get('transcript_path') or ''),
                          cwd=str(event.get('cwd') or ''), active=bool(event.get('stop_hook_active')))
    except Exception:  # noqa: BLE001 - never trap a session
        return None


AHEAD_OK, BEHIND_OK = 1, 1   # minutes (Gene, 10/20/26 12:22 AM PT: "reject timestamps more than 1 min ahead or behind")


def drift(reply: str, now_pacific):
    """Minutes the reply's closing stamp is off the clock (positive: ahead), or None when it is within a minute either
    way (since 1.4.0: Gene, 10/20/26 12:19 AM PT, a phone screenshot of "12:22 AM PT" at 12:19). The
    closing stamp is the one written last, moments before this hook runs; a stamp it cannot read is not judged."""
    lines = [ln for ln in reply.strip().splitlines() if ln.strip()]
    m = END_STAMP.search(lines[-1]) if lines else None
    if not m:
        return None
    try:
        stamped = datetime.strptime(re.sub(r'\s+', ' ', m.group(0)).upper().replace('AM', ' AM').replace('PM', ' PM').replace('  ', ' '),
                                    '%m/%d/%y %I:%M %p')
    except ValueError:
        return None
    off = round((stamped - now_pacific.replace(tzinfo=None, second=0, microsecond=0)).total_seconds() / 60)
    return None if -BEHIND_OK <= off <= AHEAD_OK else off


# A clock reading the session was handed (1.50.0, chuang-platform-kit-tickets #240): the clock hook's own record, or the
# clock in a refusal or a held reply, which the session was told to copy. stamp-gate.sh's awk reads the same three.
READ = r'(\d{1,2}/\d{1,2}/\d{2} \d{1,2}:\d{2} [AP]M)'
CLOCK_LINE = re.compile(r'Pacific clock: [A-Z][a-z]{2} ' + READ)
REFUSED_CLOCK = re.compile(r'starts "' + READ + ' PT')
HELD_CLOCK = re.compile(READ + ' PT')


def minute_of(text):
    """A stamp as a minute (a naive datetime), or None when it is no date."""
    m = re.match(r'(\d+)/(\d+)/(\d+)\s+(\d+):(\d+)\s?([AP])M', text.strip(), re.I)
    if not m:
        return None
    mo, d, y, h, mi = (int(x) for x in m.groups()[:5])
    try:
        return datetime(y + 2000 if y < 100 else y, mo, d, h % 12 + (12 if m.group(6).upper() == 'P' else 0), mi)
    except ValueError:
        return None


def stamps_of(reply: str) -> list:
    """The reply's opening stamp and the one on its last line, as written."""
    lines = [ln for ln in reply.strip().splitlines() if ln.strip()]
    found = [re.search(DATE_TIME, m.group(0)) for m in (STAMP.match(reply), END_STAMP.search(lines[-1]) if lines else None) if m]
    return [m.group(0) for m in found]


def clock_given(lines):
    """The newest clock reading the session had when it wrote its last message (a naive Pacific datetime), or None when
    the transcript's tail holds none. A clock line quoted in a file, a command or a prompt is no reading."""
    newest = given = None
    for line in lines:
        if ' PT' not in line and '"assistant"' not in line:
            continue
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        kind, m = entry.get('type'), None
        if kind == 'attachment':
            a = entry.get('attachment') or {}
            if a.get('type') == 'hook_additional_context':
                m = CLOCK_LINE.search(' '.join(map(str, a['content'])) if isinstance(a.get('content'), list) else str(a.get('content')))
        elif kind in ('user', 'assistant'):
            content = (entry.get('message') or {}).get('content')
            blocks = content if isinstance(content, list) else [{'type': 'text', 'text': content or ''}]
            blocks = [b for b in blocks if isinstance(b, dict)]
            if kind == 'assistant':
                if any(b.get('type') == 'text' and str(b.get('text')).strip() for b in blocks):
                    given = newest
                continue
            for b in blocks:
                said = b.get('content') if b.get('type') == 'tool_result' else b.get('text')
                if isinstance(said, str) and re.match(r'(<tool_use_error>)?PreToolUse:', said):
                    m = REFUSED_CLOCK.search(said) or m
                elif isinstance(said, str) and said.startswith('Stop hook feedback:'):
                    m = HELD_CLOCK.search(said) or m
        read = minute_of(m.group(1)) if m else None
        if read and (newest is None or read > newest):
            newest = read
    return given


def in_full(named: str) -> bool:
    """Whether the words after a stamp's `ticket:` are `none`, or one or more full links (LINKED) separated by commas
    with no bare #N among them. stamp-gate.sh's awk (tickets()) applies the same rule to every other message."""
    if re.match(r'none\b', named, re.I):
        return True
    m = LINKED.match(named)
    while m:
        named = named[m.end():]
        if not re.match(r'\s*,\s*[\[#]', named):
            return True
        named = named.lstrip(' \t,')
        m = LINKED.match(named)
    return False


def names_ticket(reply: str) -> tuple:
    """(opening, closing): whether the reply's opening stamp and its last line's stamp each name the ticket the turn
    works on, in full (in_full), or say `ticket: none`. The hook checks that a ticket is named, never that it is the
    right one."""
    lines = [ln for ln in reply.strip().splitlines() if ln.strip()]
    first, last = STAMP_TICKET.match(reply), END_TICKET.search(lines[-1]) if lines else None
    return bool(first) and in_full(first['named']), bool(last) and in_full(last['named'])


def ends_stamped(reply: str) -> bool:
    """The reply's last non-empty line carries the date and the time (`— 10/17/26 1:54 AM PT`): Gene, 10/14/26 1:54 AM PT,
    "Add timestamp at bottom too", after his phone showed a long reply scrolled to its end with the opening stamp off
    screen; 10/17/26, the date on the closing line too."""
    lines = [ln for ln in reply.strip().splitlines() if ln.strip()]
    return bool(lines) and bool(END_STAMP.search(lines[-1]))


def _read_tail(path):
    if not path or not os.path.exists(path):
        return []
    with open(path, 'rb') as f:
        f.seek(0, os.SEEK_END)
        size = f.tell()
        f.seek(max(0, size - TAIL))
        data = f.read().decode('utf-8', errors='replace')
    lines = data.splitlines()
    return lines[1:] if size > TAIL else lines   # the first line of a tail may be cut


def main():
    try:
        event = json.loads(sys.stdin.read() or '{}')
        out = decide(event, _read_tail)
        if out:
            print(json.dumps(out))
    except Exception:  # noqa: BLE001 - never trap a session
        pass
    return 0


if __name__ == '__main__':
    sys.exit(main())
