#!/usr/bin/env python3
"""chuang_alerts.engine: an alert watcher's engine, configured by its host (SMADPickleBot #1966).

Pinned (the positive case first):

- a service's first ERROR line is told at once, once, with the host's subject prefix and zone label, and kept as an
  open incident in the host's collection, its write handed to the host's publish_incident
- the same service's next ERROR within a minute is folded in memory (no store read, nothing told); the sweep writes
  the fold in, and 30 quiet minutes later, a new revision serving, the sweep tells its Fixed once and closes it
- a job's ERROR lines are held under its execution and told once, at the execution's end, with its step summary
- configure: the watcher's own service is required, an unknown setting refused, and the watcher's own lines ignored
- 0.5.0: a job's incident with no failure for job_stale_days (7) is closed as stale where "Also open" is written, its
  reason kept as closed_why; a recent one, a service's, a held one and the caller's own are listed or left; 0 is
  never; the one-off rule is unchanged; a row that cannot be judged is listed and never blanks the line

Run:  python -B tests/test-alerts-engine.py
"""
import logging
import os
import sys
from datetime import datetime, timezone

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..')
sys.path.insert(0, os.path.join(ROOT, 'src'))
sys.path.insert(0, os.path.join(ROOT, 'alerts', 'src'))

from chuang_alerts import engine as E  # noqa: E402

fails = []
UTC = timezone.utc   # utc-ok: fixed test instants


def check(label, got, want):
    ok = got == want
    print(f"  {'PASS' if ok else 'FAIL'}  {label}")
    if not ok:
        print(f"        got  {got!r}\n        want {want!r}")
        fails.append(label)


def at(text):
    return datetime.fromisoformat(text).replace(tzinfo=UTC)   # utc-ok: fixed test instants


class Store:
    """The store: documents by (collection, id), every call counted."""

    def __init__(self):
        self.d, self.gets = {}, 0

    def get(self, coll, key):
        self.gets += 1
        v = self.d.get((coll, key))
        return dict(v) if v is not None else None

    def set(self, coll, key, data):
        self.d[(coll, key)] = dict(data)
        if coll == E._CFG['incidents'] and E._CFG['publish_incident']:
            E._CFG['publish_incident'](key, data)

    def delete(self, coll, key):
        self.d.pop((coll, key), None)

    def all(self, coll):
        return [(k, dict(v)) for (c, k), v in list(self.d.items()) if c == coll]


class Google:
    """Google's reads: the serving revisions, an execution's lines, a job's history."""

    def __init__(self, serving=None, lines=None):
        self.serving, self.lines, self.asked = serving or set(), lines or [], []

    def execution(self, job, name):
        self.asked.append(name)
        raise OSError('404: no such execution')

    def serving_revisions(self, service):
        return set(self.serving)

    def execution_entries(self, job, execution, since):
        return list(self.lines)

    def executions(self, job):
        return []


class Outbox:
    def __init__(self):
        self.sent = []

    def __call__(self, subject, body, link=''):
        self.sent.append((subject, body, link))
        return ['slack']


PUBLISHED = []
ENTRY = {'name': 'the web site', 'broke': 'the site answered with an error', 'who': 'every visitor', 'todo': 'read it'}
JOB = {'name': 'the nightly job', 'broke': 'the nightly job failed', 'who': 'nobody', 'todo': 'rerun it', 'next': 'tomorrow'}
JOBS = {'nightly': {'steps': {'fetch': {'broke': 'nothing was fetched', 'who': 'the readers', 'todo': 'fetch by hand'},
                              'post': {}}}}


def configure():
    E._FOLD.clear()
    E._JOB_FULL.clear()
    return E.configure(project='proj', region='r1', incidents='inc', pending='pend', service='watcher',
                       subject_prefix='HOST', zone=UTC, zone_label='UTC', logger=logging.getLogger('test-engine'),
                       jobs=JOBS, job_entry=lambda job, variant: dict(JOB), service_entry=lambda s, line='': dict(ENTRY),
                       line_rule=lambda s, line: None, publish_incident=lambda k, inc: PUBLISHED.append((k, inc['open'])))


def ctx(store, out, now, google=None):
    return E.Context(store=store, google=google or Google(), send=out, now=at(now))


def service_line(when, revision='site-001'):
    return {'resource': {'type': 'cloud_run_revision', 'labels': {'service_name': 'site', 'revision_name': revision}},
            'severity': 'ERROR', 'timestamp': when, 'textPayload': 'Traceback: boom'}


# The positive case: a service's first error is told at once and kept.
cfg = configure()
store, out = Store(), Outbox()
said = E.handle(service_line('2026-10-10T18:00:00Z'), ctx(store, out, '2026-10-10T18:00:00'))
inc = store.d.get(('inc', 'service:site'))
check('a service ERROR is told at once, once, with the host prefix and zone label, and kept in the host collection',
      (said, len(out.sent), out.sent[0][0], bool(inc and inc['open']), inc and inc['revision'], PUBLISHED[-1]),
      ('service:site: told', 1, 'HOST: the site answered with an error (site, Sat 10/10/26 6:00 PM UTC)', True, 'site-001',
       ('service:site', True)))
check('  its body says what broke, who it hurts and what to do',
      [line.split(':')[0] for line in out.sent[0][1].split('\n')],
      ['What broke', ' - Traceback', 'Still fine', "Who's affected", 'Status', 'What to do'])
check('  its link is the service log page in the host project', out.sent[0][2],
      'https://console.cloud.google.com/run/detail/r1/site/logs?project=proj')

# A repeat within the debounce is counted, then the repeats within the fold's minute need no store read.
said2 = E.handle(service_line('2026-10-10T18:00:20Z'), ctx(store, out, '2026-10-10T18:00:20'))
gets = store.gets
said3 = E.handle(service_line('2026-10-10T18:00:40Z', 'site-002'), ctx(store, out, '2026-10-10T18:00:40'))
check('the next error is counted, and one within its fold minute is folded with no store read and nothing told',
      (said2, said3.split(' (')[0], store.gets - gets, len(out.sent), E._FOLD['service:site']['n']),
      ('service:site: counted (1 since the last message)', 'service:site: folded', 0, 1, 1))

# The sweep writes the fold in; 30 quiet minutes later, a new revision serving, the Fixed is told once.
done = E.sweep(ctx(store, out, '2026-10-10T18:05:00', Google(serving={'site-001'})))
inc = store.d[('inc', 'service:site')]
check('the sweep writes the folded error into the incident, tells nothing yet',
      (done, inc['count'], inc['revision'], len(out.sent), E._FOLD),
      (['service:site: 1 folded error(s) written in'], 3, 'site-002', 1, {}))
done = E.sweep(ctx(store, out, '2026-10-10T18:31:00', Google(serving={'site-003'})))
check('30 quiet minutes and a revision other than the last failing one serving: Fixed, once, and the incident closed',
      (done, len(out.sent), out.sent[-1][0], store.d[('inc', 'service:site')]['open'], PUBLISHED[-1]),
      (['service:site: Fixed sent'], 2, 'HOST: Fixed: site (Sat 10/10/26 6:31 PM UTC)', False, ('service:site', False)))
check('  a second sweep tells nothing more', (E.sweep(ctx(store, out, '2026-10-10T18:45:00')), len(out.sent)), ([], 2))

# The same revision still serving after a quiet spell: quiet, not fixed.
store2, out2 = Store(), Outbox()
E.handle(service_line('2026-10-10T18:00:00Z'), ctx(store2, out2, '2026-10-10T18:00:00'))
E.sweep(ctx(store2, out2, '2026-10-10T18:31:00', Google(serving={'site-001'})))
check('the failing revision still serving after 30 quiet minutes: "quiet, not fixed", never Fixed',
      out2.sent[-1][0], 'HOST: quiet, not fixed: site (Sat 10/10/26 6:31 PM UTC)')

# A job's lines are held under its execution and told once, at its end, with its step summary.
store3, out3 = Store(), Outbox()
line = {'resource': {'type': 'cloud_run_job', 'labels': {'job_name': 'nightly'}},
        'labels': {'run.googleapis.com/execution_name': 'nightly-abc'}, 'severity': 'ERROR',
        'timestamp': '2026-10-10T08:00:05Z', 'jsonPayload': {'message': 'nightly fetch failed (exit 1): no answer', 'step': 'fetch'}}
held = E.handle(line, ctx(store3, out3, '2026-10-10T08:00:05'))
sent_at_hold = len(out3.sent)
summary = {'jsonPayload': {'steps': {'fetch': 1, 'post': 0}}, 'severity': 'INFO'}
end = {'resource': {'type': 'cloud_run_job', 'labels': {'job_name': 'nightly'}},
       'logName': 'projects/proj/logs/cloudaudit.googleapis.com%2Fsystem_event', 'timestamp': '2026-10-10T08:01:00Z',
       'protoPayload': {'resourceName': 'namespaces/proj/executions/nightly-abc',
                        'status': {'message': 'Execution nightly-abc has failed to complete, 1/1 tasks failed.'},
                        'response': {'metadata': {'creationTimestamp': '2026-10-10T08:00:00Z'},
                                     'spec': {'template': {'spec': {'containers': [{'args': ['-u', 'run.py']}]}}},
                                     'status': {'failedCount': 1, 'completionTime': '2026-10-10T08:01:00Z'}}}}
told = E.handle(end, ctx(store3, out3, '2026-10-10T08:01:00', Google(lines=[line, summary])))
check("a job's lines are held, nothing told until its end", (held, sent_at_hold, ('pend', 'nightly-abc') in store3.d),
      ('nightly-abc: held', 0, True))
check('  its end tells one message with the failed step first, the passing step still fine',
      (told.split(' (')[0], len(out3.sent), out3.sent[0][0], out3.sent[0][1].split('\n')[:3]),
      ('nightly-abc: told', 1, 'HOST: nothing was fetched (nightly, Sat 10/10/26 8:00 AM UTC)',
       ['What broke: the nightly job, run nightly-abc of nightly, started Sat 10/10/26 8:00 AM UTC. 1 of 2 steps failed.',
        ' - fetch: no answer', 'Still fine: post']))
check('  a second end of the same execution is not told again',
      (E.handle(end, ctx(store3, out3, '2026-10-10T08:02:00', Google(lines=[line, summary]))), len(out3.sent)),
      ('nightly-abc: already told', 1))

# A run made outside Cloud Run describes itself on its lines (SMADPickleBot #2579): judged from that, by its exit.
store4, out4 = Store(), Outbox()


def described(execution, code, text='the grab ended with no court'):
    return {'resource': {'type': 'cloud_run_job', 'labels': {'job_name': 'nightly'}}, 'severity': 'ERROR',
            'timestamp': '2026-10-10T08:01:20Z', 'jsonPayload': {'message': text},
            'labels': {'run.googleapis.com/execution_name': execution, 'alerts/where': 'on the desktop',
                       'alerts/args': 'quick', 'alerts/started': '2026-10-10T08:00:00Z',
                       'alerts/ended': '2026-10-10T08:01:18Z', 'alerts/exit': str(code)}}


failed_line = described('desktop-n1-a', 1)
held4 = E.handle(failed_line, ctx(store4, out4, '2026-10-10T08:01:20'))
kept4 = dict(store4.d[('pend', 'desktop-n1-a')])
g4 = Google(lines=[failed_line])
early = E.sweep(ctx(store4, out4, '2026-10-10T08:02:20', g4))
swept = E.sweep(ctx(store4, out4, '2026-10-10T08:03:30', g4))
body4 = out4.sent[0][1] if out4.sent else ''
check('a self-described run (the positive case): its lines are held with what it says of itself',
      (held4, kept4.get('sent'), kept4.get('run')),
      ('desktop-n1-a: held', False, {'where': 'on the desktop', 'args': 'quick', 'started': '2026-10-10T08:00:00Z',
                                     'ended': '2026-10-10T08:01:18Z', 'exit': '1'}))
check('  nothing is told in its first two minutes, then one message, and the Run Admin API is never asked',
      (early, len(out4.sent), swept[0].split(' (')[0], g4.asked), ([], 1, 'desktop-n1-a: told', []))
check('  the message names the run, its place, its real start, its variant and its exit',
      body4.split('\n')[0],
      'What broke: the nightly job, run desktop-n1-a of nightly quick on the desktop, started Sat 10/10/26 8:00 AM UTC. '
      'It ended with exit 1.')
check('  it is never "(unknown)" or "still running", and its link is its own lines in the Logs Explorer',
      ('(unknown)' in body4, 'still running' in body4, 'has not finished' in body4, 'Status: still broken' in body4,
       '/logs/query;query=' in out4.sent[0][2], 'desktop-n1-a' in out4.sent[0][2], out4.sent[0][2].endswith('?project=proj')),
      (False, False, False, True, True, True, True))
second = described('desktop-n2-a', 1)
E.handle(second, ctx(store4, out4, '2026-10-11T08:01:20'))
E.sweep(ctx(store4, out4, '2026-10-11T08:04:00', Google(lines=[second])))
check('  the next run, under its own name, is told again (one shared name was "already told" for two days)',
      (len(out4.sent), 'desktop-n2-a' in out4.sent[-1][1]), (2, True))

store5, out5 = Store(), Outbox()
E.handle(described('desktop-n1-b', 0, 'a line at ERROR in a run that ended well'), ctx(store5, out5, '2026-10-10T08:01:20'))
g5 = Google()
passed = E.sweep(ctx(store5, out5, '2026-10-10T08:04:00', g5))
check('a self-described run that exited 0 passes as an execution does: nothing told, its hold dropped, nothing asked',
      (passed, len(out5.sent), ('pend', 'desktop-n1-b') in store5.d, g5.asked), (['desktop-n1-b: passed'], 0, False, []))

store6, out6 = Store(), Outbox()
plain = {k: v for k, v in described('nightly-old', 1).items() if k != 'labels'}
plain['labels'] = {'run.googleapis.com/execution_name': 'nightly-old'}
E.handle(plain, ctx(store6, out6, '2026-10-10T08:01:20'))
g6 = Google(lines=[plain])
soon = E.sweep(ctx(store6, out6, '2026-10-10T08:04:00', g6))
late = E.sweep(ctx(store6, out6, '2026-10-10T08:17:00', g6))
check('a run that says nothing of itself is an execution: it waits its 15 minutes and the Run Admin API is asked',
      (soon, g6.asked, len(out6.sent), late[0].split(' (')[0]), ([], ['nightly-old'], 1, 'nightly-old: told'))
check('described_run: {} without `alerts/where`; every label read, blanks kept as blanks',
      (E.described_run(plain), E.described_run({'labels': {'alerts/where': ' on a laptop '}})),
      ({}, {'where': 'on a laptop', 'args': '', 'started': '', 'ended': '', 'exit': ''}))

# configure itself.
try:
    E._CFG['service'] = None
    E.configure(project='x')
    refused = ''
except ValueError as e:
    refused = str(e)
check("configure refuses to run without the watcher's own service name", 'is required' in refused, True)
configure()
try:
    E.configure(service='watcher', bogus=1)
    unknown = ''
except TypeError as e:
    unknown = str(e)
check('configure refuses an unknown setting by name', 'bogus' in unknown, True)
own = {'resource': {'type': 'cloud_run_revision', 'labels': {'service_name': 'watcher'}}, 'severity': 'ERROR'}
check("the watcher's own line is ignored", E.handle(own, ctx(Store(), Outbox(), '2026-10-10T18:00:00')),
      'my own line: ignored (the backstop policy covers it)')
check('configure answers the settings in force', (cfg['incidents'], cfg['subject_prefix'], cfg['service']),
      ('inc', 'HOST', 'watcher'))
check('the fold and the held set are module objects, never replaced', (E._FOLD is E.__dict__['_FOLD'],
      type(E._JOB_FULL)), (True, set))

# decode, over the kit's pubsub.decode (0.47.0, SMADPickleBot #1933): the LogEntry, or {} for anything else.
import base64  # noqa: E402
import json  # noqa: E402


def pushed(raw):
    return {'message': {'data': raw}, 'subscription': 's'}


entry = {'severity': 'ERROR', 'textPayload': 'boom'}
check("decode: the pushed message's LogEntry (the positive case)",
      E.decode(pushed(base64.b64encode(json.dumps(entry).encode()).decode())), entry)
check("  {} for no envelope, no message, no data, empty data, bad base64, bad UTF-8, text that is not JSON, a JSON list",
      [E.decode(x) for x in (None, {}, {'message': {}}, pushed(''), pushed('!!not base64!!'),
                             pushed(base64.b64encode(b'\xff').decode()), pushed(base64.b64encode(b'hello').decode()),
                             pushed(base64.b64encode(b'[1, 2]').decode()))],
      [{}] * 8)

# 0.5.0 (SMADPickleBot #2588): a job's incident with no failure for job_stale_days is closed as stale in others_open.
configure()
NOW = '2026-11-28T12:00:00'
EIGHT_DAYS = '2026-11-20T11:00:00+00:00'


def inc(kind='job', label='nightly --task x', last=None, first=EIGHT_DAYS, **kw):
    d = {'open': True, 'kind': kind, 'label': label, 'first_at': first}
    if last is not None:
        d['last_at'] = last
    return dict(d, **kw)


def judged(rows, key='other'):
    """others_open over these incidents (written straight in, so nothing is published before it judges)."""
    s = Store()
    for k, d in rows.items():
        s.d[('inc', k)] = dict(d)
    del PUBLISHED[:]
    return E.others_open(ctx(s, Outbox(), NOW), key), s


line, s = judged({'job:old': inc(last=EIGHT_DAYS)})
kept = s.d[('inc', 'job:old')]
check('the positive case: a job incident 8 days quiet is closed as stale, its reason kept and published, not listed',
      (line, kept['open'], kept['closed_at'], kept['closed_why'], PUBLISHED),
      ('Still fine: no other alert is open', False, '2026-11-28T12:00:00+00:00', 'stale: no failure in 7 days',
       [('job:old', False)]))
line, s = judged({'job:new': inc(label='nightly', last='2026-11-26T12:00:00+00:00')})
check('  a job incident 2 days quiet is listed and left open', (line, s.d[('inc', 'job:new')]['open']),
      ('Also open: nightly', True))
check('  exactly 7 days quiet is still listed (only more than the days closes it)',
      judged({'job:edge': inc(label='edge', last='2026-11-21T12:00:00+00:00')})[0], 'Also open: edge')
check('  a job that failed again 6 days in keeps its incident at 8 days: its last_at is read, not its first_at',
      judged({'job:again': inc(label='again', last='2026-11-26T11:00:00+00:00')})[0], 'Also open: again')
line, s = judged({'service:site': inc(kind='service', label='site', last=EIGHT_DAYS),
                  'schedule:x': inc(kind='schedule', label='x', last=EIGHT_DAYS)})
check("  a service's or a schedule's incident 8 days quiet is not this rule's", (line, s.d[('inc', 'service:site')]['open']),
      ('Also open: site, x', True))
E.configure(job_stale_days=0)
never = judged({'job:old': inc(label='old', last=EIGHT_DAYS)})[0]
E.configure(job_stale_days=3)
line, s = judged({'job:mid': inc(label='mid', last='2026-11-24T11:00:00+00:00')})
E.configure(job_stale_days=E.JOB_STALE_DAYS)
check("  job_stale_days=0 never closes one; the host's own days are the reason's words",
      (never, line, s.d[('inc', 'job:mid')]['closed_why']),
      ('Also open: old', 'Still fine: no other alert is open', 'stale: no failure in 3 days'))
E.configure(one_off='cmd ')
line, s = judged({'job:cmd': inc(label='cmd x', last='2026-11-26T11:00:00+00:00'),
                  'task:t1': inc(kind='task', label='game action t1', last='2026-11-26T11:00:00+00:00'),
                  'job:cmd2': inc(label='cmd y', last='2026-11-28T00:00:00+00:00')})
E.configure(one_off='')
check('  the one-off and task rule is unchanged: after 36 hours, said as a one-off run',
      (line, s.d[('inc', 'job:cmd')]['closed_why'], s.d[('inc', 'task:t1')]['closed_why']),
      ('Also open: cmd y', 'stale: a one-off run', 'stale: a one-off run'))
line, s = judged({'job:held': inc(label='held', last=EIGHT_DAYS, held=True), 'job:mine': inc(label='mine', last=EIGHT_DAYS)},
                 key='job:mine')
check("  a held incident and the caller's own are never listed or closed",
      (line, s.d[('inc', 'job:held')]['open'], s.d[('inc', 'job:mine')]['open']),
      ('Still fine: no other alert is open', True, True))


class Unreadable:
    """A stamp whose text cannot be had: the judge raises on it, past parse_ts's own refusals."""

    def __str__(self):
        raise RuntimeError('unreadable')


line, s = judged({'job:none': {'open': True, 'kind': 'job', 'label': 'no stamp'},
                  'job:bad': inc(label='bad stamp', last='not a time'),
                  'job:boom': inc(label='boom', last=Unreadable()),
                  'job:old': inc(label='old', last=EIGHT_DAYS),
                  'job:first': inc(label='first only')})
check('  no stamp, or one that cannot be read, stays listed; a row that raises blanks nothing; first_at stands in',
      (line, s.d[('inc', 'job:old')]['open'], s.d[('inc', 'job:first')]['open']),
      ('Also open: bad stamp, boom, no stamp', False, False))
SAMPLES = [inc(last=EIGHT_DAYS), inc(last='2026-11-20T11:00:00'), inc(last='2026-11-27T11:00:00+00:00'),
           inc(kind='service', last='2026-11-01T00:00:00+00:00'), {'kind': 'job'}]
check('  stale is bool(stale_why), a zoneless stamp read as UTC',
      ([E.stale(d, at(NOW)) for d in SAMPLES], [bool(E.stale_why(d, at(NOW))) for d in SAMPLES]),
      ([True, True, False, False, False], [True, True, False, False, False]))

# 0.5.1 (SMADPickleBot #2645): where a run's result is told is no part of its identity, since a chat id may be a
# phone number and the variant is the incident's key, subject and issue title.
CANCEL = ['-u', 'court-booking.py', '--cancel-reservation', '12/01/2026 7:00 PM', '--court', 'North']
check("variant: a court cancel asked from a chat keys on its slot and court alone, never the chat",
      (E.variant_of('', CANCEL + ['--whatsapp-notify', '--reply-chat-id', '15551234567@c.us']),
       E.variant_of('', CANCEL + ['--reply-chat-id=15551234567@c.us']),
       E.variant_of('', CANCEL + ['--reply-chat-id', '120363000000000000@g.us', '--whatsapp-notify'])),
      ('--cancel-reservation 12/01/2026 7:00 PM --court North',) * 3)
check("  the other arguments stay, --only still goes",
      (E.variant_of('', ['-u', 'x.py', '--only', 'a,b', '--task', 'billing']), E.variant_of('', ['--help'])),
      ('--task billing', None))

# SMADPickleBot #3039: six lines of one event, delivered at once on six threads, are one message.
import threading  # noqa: E402
import time  # noqa: E402


class SlowStore(Store):
    """A store whose read takes long enough that, with no lock, every thread reads before any writes."""

    def get(self, coll, key):
        got = super().get(coll, key)
        time.sleep(0.05)
        return got


cfg = configure()
E._LOCKS.clear()
slow, out_race, results = SlowStore(), Outbox(), []
threads = [threading.Thread(target=lambda: results.append(
    E.handle(service_line('2026-10-10T18:00:00Z'), ctx(slow, out_race, '2026-10-10T18:00:01')))) for _ in range(6)]
for t in threads:
    t.start()
for t in threads:
    t.join()
check('six lines of one event arriving at once are told once; the other five are counted or folded',
      (len(out_race.sent), sorted(r.split(': ')[1].split(' ')[0] for r in results).count('told'), len(results)), (1, 1, 6))


class NotFound(Exception):
    response = type('R', (), {'status_code': 404})()


class NoService(Google):
    def __init__(self, err):
        super().__init__()
        self.err = err

    def serving_revisions(self, service):
        raise self.err


class Levels(logging.Handler):
    def __init__(self):
        super().__init__()
        self.seen = []

    def emit(self, record):
        self.seen.append((record.levelname, record.getMessage()))


levels = Levels()
logging.getLogger('test-engine').addHandler(levels)
logging.getLogger('test-engine').setLevel(logging.INFO)
inc_vm = {'revision': 'wa-gateway', 'label': 'wa-gateway'}
got_404 = E.same_revision(ctx(Store(), Outbox(), '2026-10-10T18:00:00', NoService(NotFound('404'))), inc_vm)
got_err = E.same_revision(ctx(Store(), Outbox(), '2026-10-10T18:00:00', NoService(OSError('timeout'))), inc_vm)
check("a source that is no Cloud Run service (404) is said at INFO and its Fixed stands; any other failed read is still a WARNING",
      (got_404, got_err, levels.seen),
      (False, False, [('INFO', "alert mailer: wa-gateway's serving revision not read (no such Cloud Run service)"),
                      ('WARNING', "alert mailer: wa-gateway's serving revision not read (OSError)")]))

print(f"\n{len(fails)} failure(s)")
sys.exit(1 if fails else 0)
