#!/usr/bin/env python3
"""chuang_alerts.engine: the paths test-alerts-engine.py leaves out (to raise its unit coverage).

Pinned (the positive case first):

- the small helpers: parse_ts, variant_of, only_steps, entry_text, step_error, and_join, system_key, clean
- FirestoreStore over a fake client, and Google's REST reads over a fake session (no network)
- Context.tell refuses with no sender and when no channel took it
- a job's Fixed, its partly fixed, a pass that ran none of the failed steps, a smoke test, an audit entry's paths
- a job line held in full, a schedule's failure, its held retry, its retry passed, its Fixed by the sweep
- a task the queue gave up on, a Cloud Build failure, a pending build, a roll-up, the sweep's failures kept apart
- a dead-letter incident told, read or not, closed; another policy told in its own words; handle's dispatch

Run:  python -B tests/test-alerts-engine-paths.py
"""
import logging
import os
import sys
from datetime import datetime, timedelta, timezone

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
    def __init__(self):
        self.d = {}

    def get(self, coll, key):
        v = self.d.get((coll, key))
        return dict(v) if v is not None else None

    def set(self, coll, key, data):
        self.d[(coll, key)] = dict(data)

    def delete(self, coll, key):
        self.d.pop((coll, key), None)

    def all(self, coll):
        return [(k, dict(v)) for (c, k), v in list(self.d.items()) if c == coll]


class BrokenStore(Store):
    def all(self, coll):
        raise OSError('store down')


class Google:
    """Google's reads, each answered from a table or raising when its value is an exception."""

    def __init__(self, **kw):
        self.kw = kw

    def _get(self, name, default):
        v = self.kw.get(name, default)
        if isinstance(v, Exception):
            raise v
        return v

    def execution_entries(self, job, execution, since):
        return self._get('entries', [])

    def executions(self, job):
        return self._get('executions', [])

    def execution(self, job, name):
        return self._get('execution', {})

    def serving_revisions(self, service):
        return self._get('serving', set())

    def last_ok_attempt(self, job_id, before):
        return self._get('last_ok', None)

    def retry_config(self, job_id):
        return self._get('retry', {})

    def build(self, build_id):
        return self._get('build', {})

    def build_errors(self, build_id):
        return self._get('build_errors', [])

    def last_ok_build(self, tag, before):
        return self._get('last_ok_build', None)

    def dead_letters(self, subscription, limit=100):
        return self._get('dead', [])


class Outbox:
    def __init__(self):
        self.sent = []

    def __call__(self, subject, body, link=''):
        self.sent.append((subject, body, link))
        return ['slack']


ENTRY = {'name': 'the thing', 'broke': 'the thing broke', 'who': 'its users', 'todo': 'look', 'queue': 'q1',
         'log': 'https://logs.example/dl', 'next': 'tomorrow'}
JOBS = {'nightly': {'steps': {'fetch': {'broke': 'nothing was fetched', 'who': 'the readers', 'todo': 'fetch by hand'},
                              'post': {}}}}


def describe_dl(payload, attributes):
    if (payload or {}).get('step'):
        return {'step': payload['step'], 'run': payload['run'], 'day': payload['day'], 'source': payload.get('src', '')}
    return {'what': (payload or {}).get('what', 'a message'), 'source': (attributes or {}).get('src', '')}


def configure(**extra):
    E._FOLD.clear()
    E._JOB_FULL.clear()
    kw = dict(project='proj', region='r1', incidents='inc', pending='pend', service='watcher', subject_prefix='HOST',
              zone=UTC, zone_label='UTC', logger=logging.getLogger('test-engine-paths'), jobs=JOBS,
              job_entry=lambda job, variant: dict(ENTRY), service_entry=lambda s, line='': dict(ENTRY),
              schedule_entry=lambda j: dict(ENTRY), task_entry=lambda a: dict(ENTRY), build_entry=lambda t: dict(ENTRY),
              dead_letter_entry=lambda t: dict(ENTRY), line_rule=lambda s, line: None, task_queue='tq',
              describe_task=lambda name: ('send', 'for a member'), describe_dead_letter=describe_dl,
              dead_letter_command='run-dlq --queue {queue}', dead_letters={'events-dead-letter': {}},
              publish_incident=None, firestore_client=None, one_off='', job_stale_days=7)
    kw.update(extra)
    logging.getLogger('test-engine-paths').setLevel(logging.CRITICAL)
    return E.configure(**kw)


def ctx(store, out, now, google=None):
    return E.Context(store=store, google=google or Google(), send=out, now=at(now))


configure()

# ---------------------------------------------------------------- helpers
check('parse_ts: a nanosecond Logging stamp trimmed and aware (the positive case)',
      E.parse_ts('2026-10-10T18:00:00.123456789Z'), datetime(2026, 10, 10, 18, 0, 0, 123456, tzinfo=UTC))  # utc-ok: a fixed instant
check('  None for nothing, a datetime as is, a zoneless stamp as UTC',
      (E.parse_ts(''), E.parse_ts(at('2026-10-10T00:00:00')), E.parse_ts('2026-10-10T01:02:03')),
      (None, at('2026-10-10T00:00:00'), at('2026-10-10T01:02:03')))
check('  a date-only stamp parses too', E.parse_ts('2026-10-10'), at('2026-10-10T00:00:00'))
check('iso: a stored instant to the second', E.iso(at('2026-10-10T01:02:03')), '2026-10-10T01:02:03+00:00')
check('pt: the configured label', E.pt('2026-10-10T18:00:00Z'), 'Sat 10/10/26 6:00 PM UTC')
configure(zone_label='')
check('  no label: the zone word', E.pt('2026-10-10T18:00:00Z').startswith('Sat 10/10/26 6:00 PM'), True)
configure()
check('clean: one line, trimmed to LINE_CHARS', (E.clean('a\n  b'), len(E.clean('x' * 400)), E.clean('x' * 400)[-1]),
      ('a b', E.LINE_CHARS, '…'))
check('system_key: slashes and spaces become underscores, empty parts left out',
      E.system_key('job', 'a/b c', '', 'x'), 'job:a_b_c:x')
check('variant_of: interpreter, script, --only and reply chat left out',
      E.variant_of(None, ['-u', 'w.py', '--task', 'b', '--only', 's1', '--reply-chat-id', '123', '--whatsapp-notify',
                          '--only=x', '--reply-chat-id=9']), '--task b')
check('  None for a smoke test, -h and python -c', (E.variant_of(None, ['--help']), E.variant_of(None, ['-h']),
                                                     E.variant_of(None, ['-c', 'x'])), (None, None, None))
check('only_steps: --only a,b, --only=c, none', (E.only_steps(['--only', 'a,b']), E.only_steps(['--only=c,']),
                                                 E.only_steps(['x']), E.only_steps(None)), (['a', 'b'], ['c'], [], []))
check('entry_text: message, text, request, audit status, other json, nothing',
      (E.entry_text({'jsonPayload': {'message': 'm'}}), E.entry_text({'textPayload': 't'}),
       E.entry_text({'httpRequest': {'requestMethod': 'GET', 'requestUrl': 'https://h.example/p?q', 'status': 500}}),
       E.entry_text({'protoPayload': {'status': {'message': 'denied'}}}), E.entry_text({'jsonPayload': {'k': 1}}),
       E.entry_text({})),
      ('m', 't', 'GET /p?q answered 500', 'denied', '{"k": 1}', '(no message)'))
check('step_error: the error after the exit, ERROR: dropped; the text itself otherwise',
      (E.step_error('w fetch failed (exit 1): ERROR: no answer'), E.step_error('plain'), E.step_error(None)),
      ('no answer', 'plain', ''))
check('and_join: none, one, two, three', (E.and_join([]), E.and_join(['a', '']), E.and_join(['a', 'b']),
                                          E.and_join(['a', 'b', 'c'])), ('', 'a', 'a and b', 'a, b and c'))
try:
    E._need('nope_never_configured')
    check('_need raises for a lookup never given', 'no error', 'RuntimeError')
except (RuntimeError, KeyError) as e:
    check('_need raises for a lookup never given', type(e).__name__ in ('RuntimeError', 'KeyError'), True)
configure(schedule_entry=None)
try:
    E._need('schedule_entry')
    check('_need names a lookup configured as None', 'no error', 'RuntimeError')
except RuntimeError as e:
    check('_need names a lookup configured as None', 'schedule_entry' in str(e), True)
configure()
check('instant_now is aware UTC', E.instant_now().tzinfo, UTC)

# ---------------------------------------------------------------- FirestoreStore over a fake client


class Snap:
    def __init__(self, doc_id, data):
        self.id, self._data, self.exists = doc_id, data, data is not None

    def to_dict(self):
        return dict(self._data)


class Doc:
    def __init__(self, db, coll, key):
        self.db, self.coll, self.key = db, coll, key

    def get(self):
        return Snap(self.key, self.db.data.get((self.coll, self.key)))

    def set(self, data):
        self.db.data[(self.coll, self.key)] = dict(data)

    def delete(self):
        self.db.data.pop((self.coll, self.key), None)


class Coll:
    def __init__(self, db, name):
        self.db, self.name = db, name

    def document(self, key):
        return Doc(self.db, self.name, key)

    def stream(self):
        return [Snap(k, v) for (c, k), v in self.db.data.items() if c == self.name]


class FakeDb:
    def __init__(self):
        self.data = {}

    def collection(self, name):
        return Coll(self, name)


published = []
db = FakeDb()
configure(publish_incident=lambda k, d: published.append(k), firestore_client=lambda: db)
fs = E.FirestoreStore()
fs.set('inc', 'a', {'open': True})
fs.set('pend', 'b', {'x': 1})
check('FirestoreStore: a write read back, an incident write published, a pending one not (the positive case)',
      (fs.get('inc', 'a'), fs.get('inc', 'missing'), published, sorted(fs.all('pend'))),
      ({'open': True}, None, ['a'], [('b', {'x': 1})]))
fs.delete('pend', 'b')
check('  delete removes it', fs.get('pend', 'b'), None)
check('  Context makes its store on first use', isinstance(E.Context(send=Outbox()).store, E.FirestoreStore), True)
configure()
check('  Context makes Google on first use, with the configured project',
      E.Context(send=Outbox()).google.project, 'proj')

# ---------------------------------------------------------------- Google over a fake session


class Resp:
    def __init__(self, status=200, data=None):
        self.status_code, self._data = status, data or {}

    def json(self):
        return self._data

    def raise_for_status(self):
        if self.status_code >= 400:
            err = OSError(f'HTTP {self.status_code}')
            err.response = self
            raise err


class Session:
    def __init__(self, routes):
        self.routes, self.calls = routes, []

    def _answer(self, verb, url, kw):
        self.calls.append((verb, url, kw))
        for part, resp in self.routes:
            if part in url:
                if isinstance(resp, Exception):
                    raise resp
                return resp(kw) if callable(resp) else resp
        return Resp(404)

    def get(self, url, **kw):
        return self._answer('GET', url, kw)

    def post(self, url, **kw):
        return self._answer('POST', url, kw)


import base64, json  # noqa: E401,E402
data = base64.b64encode(json.dumps({'what': 'w'}).encode()).decode()
sess = Session([
    ('entries:list', lambda kw: Resp(200, {'entries': [{'timestamp': '2026-10-09T00:00:00Z', 'textPayload': 'ERROR x'}]})),
    ('/executions/ex1', Resp(200, {'name': 'ex1'})),
    ('/executions', Resp(200, {'executions': [{'name': 'ex1'}]})),
    ('/services/site', Resp(200, {'trafficStatuses': [{'revision': 'r1', 'percent': 100}, {'revision': 'r0', 'percent': 0}]})),
    ('cloudscheduler', Resp(200, {'retryConfig': {'retryCount': 1}})),
    ('builds/b1', Resp(200, {'id': 'b1'})),
    ('locations/r1/builds/b2', Resp(200, {'id': 'b2'})),
    ('builds/b2', Resp(404)),
    (':pull', Resp(200, {'receivedMessages': [{'ackId': 'a1', 'message': {'messageId': 'm1', 'publishTime': 'p',
                                                                          'data': data}},
                                              {'ackId': 'a2', 'message': {'messageId': 'm2', 'data': base64.b64encode(b'\xff\xfe').decode()}}]})),
    (':modifyAckDeadline', OSError('lease refused')),
    ('/builds', Resp(200, {'builds': [{'finishTime': '2026-10-08T00:00:00Z'}, {'finishTime': '2026-10-09T00:00:00Z'},
                                      {'finishTime': '2026-10-11T00:00:00Z'}, {'finishTime': '2026-10-07T00:00:00Z',
                                                                               'tags': ['x']}]})),
])
g = E.Google(session=sess)
check('Google.entries: the entries of one page (the positive case)', len(g.entries('f')), 1)
check('  execution_entries asks Logging', len(g.execution_entries('nightly', 'ex1', at('2026-10-10T00:00:00'))), 1)
check('  executions and one execution', (g.executions('nightly'), g.execution('nightly', 'ex1')),
      ([{'name': 'ex1'}], {'name': 'ex1'}))
check('  serving revisions: only those with traffic', g.serving_revisions('site'), {'r1'})
check('  last_ok_attempt: the stamp', g.last_ok_attempt('j', at('2026-10-10T00:00:00')), at('2026-10-09T00:00:00'))
check('  retry_config', g.retry_config('j'), {'retryCount': 1})
check('  build: global, then the region on a 404', (g.build('b1'), g.build('b2')), ({'id': 'b1'}, {'id': 'b2'}))
check('  build_errors: the lines as text', g.build_errors('b1'), ['ERROR x'])
rows = g.dead_letters('dl')
check('  dead_letters: read and handed back, an unreadable payload None, a refused hand-back only logged',
      [(r['id'], r['payload']) for r in rows], [('m1', {'what': 'w'}), ('m2', None)])
check('  last_ok_build: the newest untagged success before', g.last_ok_build('', at('2026-10-10T00:00:00')),
      at('2026-10-09T00:00:00'))
check('  last_ok_build with a tag', g.last_ok_build('x', at('2026-10-10T00:00:00')), at('2026-10-09T00:00:00'))
g2 = E.Google(session=Session([]))
try:
    g2.build('nope')
    check('  a build neither place has raises', 'no error', 'OSError')
except OSError:
    check('  a build neither place has raises', True, True)
from chuang_platform_kit import google_auth  # noqa: E402
_real_session = google_auth.authorized_session
fake_session = Session([])
google_auth.authorized_session = lambda scope, fallback=True: fake_session
g4 = E.Google()
check('  session: made once from the kit, never the network', (g4.session() is fake_session, g4.session() is fake_session),
      (True, True))
google_auth.authorized_session = lambda scope, fallback=True: None
try:
    E.Google().session()
    check('  no credentials: a RuntimeError', 'no error', 'RuntimeError')
except RuntimeError as e:
    check('  no credentials: a RuntimeError', 'no application default credentials' in str(e), True)
google_auth.authorized_session = _real_session
g3 = E.Google(session=Session([(':pull', Resp(200, {}))]))
check('  dead_letters with none waiting asks no hand-back', (g3.dead_letters('dl'), len(g3._session.calls)), ([], 1))

# ---------------------------------------------------------------- Context.tell
try:
    E.Context(store=Store(), send=None).tell('s', 'b')
    check('Context.tell with no sender raises', 'no error', 'RuntimeError')
except RuntimeError as e:
    check('Context.tell with no sender raises', 'deliver' in str(e), True)
try:
    E.Context(store=Store(), send=lambda s, b, l: []).tell('s', 'b')
    check('  and when no channel took it', 'no error', 'RuntimeError')
except RuntimeError as e:
    check('  and when no channel took it', 'neither' in str(e), True)

# ---------------------------------------------------------------- others_open
check('others_open: a store that cannot be read gives an empty line',
      E.others_open(ctx(BrokenStore(), Outbox(), '2026-10-10T00:00:00'), 'k'), '')
configure(one_off='hand-')
s = Store()
s.set('inc', 'x', {'open': True, 'kind': 'job', 'label': 'hand-run', 'last_at': '2026-10-01T00:00:00Z'})
s.set('inc', 'y', {'open': True, 'kind': 'job', 'label': 'hand-two', 'last_at': 'not a time'})
s.set('inc', 'z', {'open': True, 'kind': 'job', 'label': 'hand-three'})
check('  a one-off 9 days old closes as stale; an unreadable or missing stamp is listed',
      (E.others_open(ctx(s, Outbox(), '2026-10-10T00:00:00'), 'k'), s.d[('inc', 'x')].get('closed_why')),
      ('Also open: hand-three, hand-two', 'stale: a one-off run'))
configure()

# ---------------------------------------------------------------- the sweep's own closes (0.6.0)
JOB = {'open': True, 'kind': 'job', 'label': 'nightly', 'first_at': '2026-10-01T09:00:00Z', 'last_at': '2026-10-01T09:00:00Z',
       'count': 1, 'link': 'https://log'}


def swept(inc, now, **extra):
    """(what the sweep did, the messages, the incident after) for one stored incident, no other alert told."""
    configure(**extra)
    st, sent = Store(), []
    st.set('inc', 'job:nightly', inc)
    did = E.sweep(E.Context(store=st, google=Google(), send=lambda sub, body, link: sent.append((sub, body)) or ['slack'], now=at(now)))
    configure()
    return did, sent, st.d[('inc', 'job:nightly')]


did, sent, inc = swept(JOB, '2026-10-08T09:00:01')
check('sweep: a job incident quiet for 7 days is closed with no other alert told, and nothing is sent (the positive case)',
      (did, sent, inc['open'], inc['closed_why']), (['job:nightly: closed as stale: no failure in 7 days'], [], False, 'stale: no failure in 7 days'))
check('  one quiet for 6 days stays open', swept(JOB, '2026-10-07T09:00:00')[2]['open'], True)
check('  job_stale_days=0 never closes one', swept(JOB, '2026-12-01T09:00:00', job_stale_days=0)[2]['open'], True)
asked = []
did, sent, inc = swept(JOB, '2026-10-02T10:00:00', passed_elsewhere=lambda i: asked.append(i['label']) or '2026-10-02T09:00:00Z')
check('  passed_elsewhere: a pass after the last failure sends one Fixed and closes it',
      (did, len(sent), sent[0][0], 'nightly passed at Fri 10/2/26 9:00 AM UTC. It had failed since Thu 10/1/26 9:00 AM UTC (1 failed run(s)).' in sent[0][1],
       inc['open'], 'closed_why' in inc, asked),
      (['job:nightly: Fixed sent (passed elsewhere)'], 1, 'HOST: Fixed: nightly (Fri 10/2/26 9:00 AM UTC)', True, False, False, ['nightly']))
check('  a pass before the failure, at it, or none, closes nothing',
      [swept(JOB, '2026-10-02T10:00:00', passed_elsewhere=lambda i, w=w: w)[:2] for w in ('2026-09-30T09:00:00Z', JOB['last_at'], None)], [([], [])] * 3)
check('  a host read that raises tells nothing, and the stale close still stands behind it',
      (swept(JOB, '2026-10-02T10:00:00', passed_elsewhere=lambda i: 1 / 0)[:2], swept(JOB, '2026-10-09T10:00:00', passed_elsewhere=lambda i: 1 / 0)[0]),
      (([], []), ['job:nightly: closed as stale: no failure in 7 days']))
check('  a dead letter is neither asked nor closed: its messages wait for a person',
      swept(dict(JOB, kind='dead_letter'), '2026-12-01T09:00:00', passed_elsewhere=lambda i: '2026-11-30T09:00:00Z')[2]['open'], True)

# ---------------------------------------------------------------- jobs
s, o = Store(), Outbox()
s.set('inc', 'job:nightly', {'open': True, 'kind': 'job', 'label': 'nightly', 'first_at': '2026-10-09T00:00:00Z',
                              'count': 2, 'failed_steps': ['fetch']})
s.set('pend', 'ex2', {'kind': 'job', 'entries': []})
said = E.handle_job_end(ctx(s, o, '2026-10-10T00:00:00'), 'nightly', 'ex2', None, ['-u', 'r.py'], True,
                        '2026-10-09T23:59:00Z', at('2026-10-10T00:00:00'))
check('a job that passes after failing: Fixed told, the incident closed, its hold dropped (the positive case)',
      (said, o.sent[0][0], s.d[('inc', 'job:nightly')]['open'], ('pend', 'ex2') in s.d),
      ('ex2: Fixed sent', 'HOST: Fixed: nightly (Sat 10/10/26 12:00 AM UTC)', False, False))
check('  a pass with nothing open', E.handle_job_end(ctx(s, o, '2026-10-10T00:00:00'), 'nightly', 'ex3', None, [], True,
                                                     None, None), 'ex3: passed')
s.set('inc', 'job:nightly', {'open': True, 'kind': 'job', 'label': 'nightly', 'first_at': '2026-10-09T00:00:00Z',
                              'failed_steps': ['fetch', 'post']})
said = E.handle_job_end(ctx(s, o, '2026-10-10T00:00:00'), 'nightly', 'ex4', None, ['--only', 'fetch'], True, None, None)
check('  a pass of some failed steps: partly fixed, the rest kept failing',
      (said, o.sent[-1][1], s.d[('inc', 'job:nightly')]['failed_steps']),
      ('ex4: partly fixed', 'Fixed: fetch passed in run ex4 at Sat 10/10/26 12:00 AM UTC. Still failing: post.', ['post']))
check('  a pass of none of the failed steps',
      E.handle_job_end(ctx(s, o, '2026-10-10T00:00:00'), 'nightly', 'ex5', None, ['--only', 'other'], True, None, None),
      'ex5: passed, but ran none of the failed steps')
s.set('pend', 'ex6', {'kind': 'job'})
check('  a smoke test drops its hold', (E.handle_job_end(ctx(s, o, '2026-10-10T00:00:00'), 'nightly', 'ex6', None,
                                                         ['--help'], False, None, None), ('pend', 'ex6') in s.d),
      ('ex6: a smoke test or hand command, not an alert', False))

# A failure whose lines cannot be read, with a history and a recovery after it.
s, o = Store(), Outbox()
s.set('pend', 'ex7', {'kind': 'job', 'entries': [{'severity': 'ERROR', 'jsonPayload': {'message': 'boom'}},
                                                  {'severity': 'ERROR', 'jsonPayload': {'message': 'boom'}},
                                                  {'severity': 'INFO', 'jsonPayload': {'message': 'fine'}}]})
s.set('inc', 'job:nightly', {'open': True, 'kind': 'job', 'label': 'nightly', 'first_at': '2026-10-09T00:00:00Z',
                              'count': 1, 'failed_steps': ['post']})
hist = [{'createTime': '2026-10-08T00:00:00Z', 'completionTime': '2026-10-08T00:05:00Z', 'succeededCount': 1},
        {'createTime': '2026-10-07T00:00:00Z', 'completionTime': '2026-10-07T00:05:00Z', 'succeededCount': 1},
        {'createTime': '2026-10-10T01:00:00Z', 'completionTime': '2026-10-10T01:05:00Z', 'succeededCount': 1},
        {'createTime': '2026-10-06T00:00:00Z', 'completionTime': '2026-10-06T00:05:00Z'},
        {'createTime': '2026-10-05T00:00:00Z', 'template': {'containers': [{'args': ['other']}]}}]
said = E.handle_job_end(ctx(s, o, '2026-10-10T02:00:00', Google(entries=OSError('x'), executions=hist)), 'nightly', 'ex7',
                        None, [], False, '2026-10-10T00:00:00Z', None, condition='It failed hard.')
body = o.sent[0][1]
check('a failure whose lines are not read tells the held ones, "still running", recovered, the last good run',
      (said.split(' (')[0], ' - boom' in body, 'It has logged errors for 15 minutes' in body,
       'Status: still running. Last good run: Thu 10/8/26 12:05 AM UTC' in body, "Who's affected: its users" in body,
       s.d[('inc', 'job:nightly')]['count']),
      ('ex7: told', True, True, True, True, 2))
s, o = Store(), Outbox()
E.handle_job_end(ctx(s, o, '2026-10-10T02:00:00', Google(executions=hist)), 'nightly', 'ex8', None, [], False,
                 '2026-10-10T00:00:00Z', at('2026-10-10T00:10:00'), condition='Exit 1.')
check('  a recovered failure is told as already recovered and kept closed',
      ('already recovered' in o.sent[0][1], ' - Exit 1.' in o.sent[0][1], s.d[('inc', 'job:nightly')]['open'],
       'Otherwise it runs again' in o.sent[0][1]), (True, True, False, False))
s, o = Store(), Outbox()
E.handle_job_end(ctx(s, o, '2026-10-10T02:00:00', Google(executions=OSError('down'))), 'nightly', 'ex9', None, [], False,
                 '2026-10-10T00:00:00Z', at('2026-10-10T00:10:00'))
check('  an unread history: "not known", "It failed."',
      ('It failed.' in o.sent[0][1], 'not known (the run history could not be read)' in o.sent[0][1]), (True, True))
s, o = Store(), Outbox()
E.handle_job_end(ctx(s, o, '2026-10-10T02:00:00', Google(executions=[hist[3]],
                                                         entries=[{'severity': 'ERROR', 'jsonPayload': {
                                                             'message': 'x fetch failed (exit 2): gone', 'step': 'fetch'}}])),
                 'nightly', 'ex10', None, [], False, '2026-10-10T00:00:00Z', at('2026-10-10T00:10:00'))
check('  a failed step with no summary: its count, its words, none on record',
      ('1 step(s) failed.' in o.sent[0][1], 'none on record (back to' in o.sent[0][1],
       'fetch: fetch by hand' in o.sent[0][1], o.sent[0][0].startswith('HOST: nothing was fetched')),
      (True, True, True, True))

# on_job_event: an audit entry that is no end, and a success.
check('on_job_event: an audit entry that is no end',
      E.on_job_event(ctx(Store(), Outbox(), '2026-10-10T00:00:00'), {
          'resource': {'labels': {'job_name': 'nightly'}},
          'protoPayload': {'resourceName': 'x/executions/e1', 'status': {'message': 'started'}, 'response': {}}}),
      'e1: not an end (started)')
check('  a success with nothing open passes',
      E.on_job_event(ctx(Store(), Outbox(), '2026-10-10T00:00:00'), {
          'resource': {'labels': {'job_name': 'nightly'}}, 'timestamp': '2026-10-10T00:00:00Z',
          'protoPayload': {'resourceName': 'x/executions/e2', 'status': {'message': 'completed successfully'},
                           'response': {'status': {'succeededCount': 1,
                                                   'conditions': [{'type': 'Completed', 'message': 'ok'}]}}}}),
      'e2: passed')

# on_job_line: no execution, already told, held in full.
c = ctx(Store(), Outbox(), '2026-10-10T00:00:00')
check('on_job_line: a line with no execution is ignored', E.on_job_line(c, {'labels': {}}),
      'a job line with no execution: ignored')
c.store.set('pend', 'told1', {'sent': True})
line = {'labels': {'run.googleapis.com/execution_name': 'told1'}, 'resource': {'labels': {'job_name': 'nightly'}}}
check('  a told one is already told, then held in full from memory',
      (E.on_job_line(c, line), E.on_job_line(c, line)), ('told1: already told', 'told1: held in full'))
c.store.set('pend', 'full1', {'sent': False, 'entries': [{}] * 20})
check('  a hold of 20 lines takes no more', E.on_job_line(c, dict(line, labels={'run.googleapis.com/execution_name': 'full1'})),
      'full1: held in full')
c.store.set('pend', 'near1', {'sent': False, 'entries': [{}] * 19})
check('  the 20th line fills it', (E.on_job_line(c, dict(line, labels={'run.googleapis.com/execution_name': 'near1'})),
                                   'near1' in E._JOB_FULL), ('near1: held', True))

# sweep_job: an execution read from the Run Admin API.
s, o = Store(), Outbox()
x = {'completionTime': '2026-10-10T00:05:00Z', 'succeededCount': 1, 'createTime': '2026-10-10T00:00:00Z',
     'conditions': [{'type': 'Completed', 'message': 'done'}], 'template': {'containers': [{'args': ['-u', 'r.py']}]}}
check('sweep_job: an execution read as passed passes', E.sweep_job(ctx(s, o, '2026-10-10T01:00:00', Google(execution=x)),
                                                                   'ex11', {'job': 'nightly'}), 'ex11: passed')

# ---------------------------------------------------------------- schedules


def attempt(when, status='UNAVAILABLE', job='daily'):
    return {'resource': {'type': 'cloud_scheduler_job', 'labels': {'job_id': job}}, 'severity': 'ERROR' if status else 'INFO',
            'timestamp': when, 'jsonPayload': {'@type': E.SCHEDULER_FINISHED, 'status': status, 'debugInfo': 'down',
                                               'url': 'https://run.googleapis.com/v2/projects/p/locations/r/jobs/daily:run'}}


s, o = Store(), Outbox()
said = E.handle(attempt('2026-10-10T08:00:00Z'), ctx(s, o, '2026-10-10T08:00:00', Google(last_ok=at('2026-10-09T08:00:00'))))
check('a schedule failure with no retries is told at once (the positive case)',
      (said, o.sent[0][0], ' - UNAVAILABLE: down (target: the Cloud Run Job daily)' in o.sent[0][1],
       'Last good run: Fri 10/9/26 8:00 AM UTC' in o.sent[0][1]),
      ('schedule:daily: told', 'HOST: the thing broke (daily, Sat 10/10/26 8:00 AM UTC)', True, True))
said = E.handle(attempt('2026-10-10T08:10:00Z'), ctx(s, o, '2026-10-10T08:10:00', Google(last_ok=OSError('x'))))
check('  a second failure within 30 minutes is counted', said, 'schedule:daily: counted (1 since the last message)')
said = E.handle(attempt('2026-10-10T08:40:00Z'), ctx(s, o, '2026-10-10T08:40:00'))
check('  a failure 40 minutes on rolls up the counted ones',
      (said, o.sent[-1][0].startswith('HOST: still failing: the thing broke'), s.d[('inc', 'schedule:daily')]['unsent']),
      ('schedule:daily: roll-up told', True, 0))
said = E.handle(attempt('2026-10-10T09:00:00Z', status=''), ctx(s, o, '2026-10-10T09:00:00'))
check('  a delivered success closes it with its Fixed',
      (said, o.sent[-1][0], s.d[('inc', 'schedule:daily')]['open']),
      ('daily: Fixed sent', 'HOST: Fixed: schedule daily (Sat 10/10/26 9:00 AM UTC)', False))
check('  a success with nothing open is ok', E.handle(attempt('2026-10-10T09:05:00Z', status=''),
                                                       ctx(s, o, '2026-10-10T09:05:00')), 'daily: ok')

# A schedule with retries is held; its retry fails too; and another whose retry passes tells nobody.
s, o = Store(), Outbox()
g = Google(retry={'retryCount': 2, 'minBackoffDuration': '60s'})
said = E.handle(attempt('2026-10-10T08:00:00Z'), ctx(s, o, '2026-10-10T08:00:00', g))
check('a schedule with retries is held for its backoff and two minutes',
      (said, len(o.sent)), ('daily: held for its retry until Sat 10/10/26 8:03 AM UTC', 0))
said = E.handle(attempt('2026-10-10T08:01:00Z'), ctx(s, o, '2026-10-10T08:01:00', g))
check('  its retry failing tells both attempts at once',
      (said, 'and its retry at Sat 10/10/26 8:01 AM UTC failed too' in o.sent[0][1]), ('schedule:daily: told', True))
s, o = Store(), Outbox()
E.handle(attempt('2026-10-10T08:00:00Z'), ctx(s, o, '2026-10-10T08:00:00', g))
said = E.handle(attempt('2026-10-10T08:01:00Z', status=''), ctx(s, o, '2026-10-10T08:01:00', g))
check('  a retry that passes closes it with nothing told',
      (said, len(o.sent), s.d[('inc', 'schedule:daily')]['open']), ('daily: retry passed, nothing told', 0, False))
s, o = Store(), Outbox()
E.handle(attempt('2026-10-10T08:00:00Z'), ctx(s, o, '2026-10-10T08:00:00', g))
done = E.sweep(ctx(s, o, '2026-10-10T08:05:00', g))
check('  the sweep tells a held one whose retry never answered',
      (done, 'its retry had not answered by Sat 10/10/26 8:05 AM UTC' in o.sent[0][1]), (['schedule:daily: told'], True))
done = E.sweep(ctx(s, o, '2026-10-10T09:00:00', Google(last_ok=at('2026-10-10T08:50:00'))))
check('  the sweep closes it from the attempt history', done, ['daily: Fixed sent'])
check('retry_window: an unread setting and no retries tell at once; a backoff is read',
      (E.retry_window(ctx(Store(), o, '2026-10-10T00:00:00', Google(retry=OSError('x'))), 'j'),
       E.retry_window(ctx(Store(), o, '2026-10-10T00:00:00', Google(retry={})), 'j'),
       E.retry_window(ctx(Store(), o, '2026-10-10T00:00:00', Google(retry={'retryCount': 1, 'minBackoffDuration': '5.5s'})), 'j')),
      (None, None, timedelta(seconds=5.5) + E.RETRY_SLACK))
check('  _seconds of nothing is 0', E._seconds(None), 0.0)
check('passed_since: an unread history is None',
      E.passed_since(ctx(Store(), o, '2026-10-10T00:00:00', Google(last_ok=OSError('x'))), {'label': 'j', 'last_at': '2026-10-09T00:00:00Z'}), None)
# A pass between failures nothing delivered: the old one ends first, the new failure is a new incident.
s, o = Store(), Outbox()
E.handle(attempt('2026-10-10T08:00:00Z'), ctx(s, o, '2026-10-10T08:00:00'))
said = E.handle(attempt('2026-10-10T08:20:00Z'), ctx(s, o, '2026-10-10T08:20:00', Google(last_ok=at('2026-10-10T08:10:00'))))
check('  a pass nothing delivered, then a failure: Fixed, then a new message',
      (said, [m[0].split(':')[1].split(' (')[0].strip() for m in o.sent]), ('schedule:daily: told', ['the thing broke', 'Fixed', 'the thing broke']))

# ---------------------------------------------------------------- services
s, o = Store(), Outbox()
sched_5xx = {'resource': {'type': 'cloud_run_revision', 'labels': {'service_name': 'api'}},
             'httpRequest': {'userAgent': 'Google-Cloud-Scheduler', 'status': 503}}
check("a 5xx to Cloud Scheduler's call is the schedule's to tell", E.handle(sched_5xx, ctx(s, o, '2026-10-10T00:00:00')),
      "api: a 503 to Cloud Scheduler's call: its schedule's attempt tells it")
configure(line_rule=lambda svc, line: 2)
fn = {'resource': {'type': 'cloud_function', 'labels': {'function_name': 'hook'}}, 'severity': 'ERROR',
      'timestamp': '2026-10-10T00:00:00Z', 'textPayload': 'bad'}
s.set('inc', 'service:hook:rule2', {'open': False, 'closed_at': '2026-10-09T00:00:00Z'})
check('a function line under a line rule is its own incident, with the last closed time',
      (E.handle(fn, ctx(s, o, '2026-10-10T00:00:00')), 'no errors from Fri 10/9/26 12:00 AM UTC' in o.sent[-1][1]),
      ('service:hook:rule2: told', True))
configure()
s.set('inc', 'service:hook', {'open': True, 'kind': 'service', 'label': 'hook', 'first_at': '2026-10-10T00:00:00Z',
                               'last_at': '2026-10-10T00:20:00Z', 'last_sent_at': '2026-10-10T00:00:00Z', 'unsent': 2,
                               'count': 3, 'last_line': 'bad', 'revision': 'h1'})
done = E.sweep(ctx(s, o, '2026-10-10T00:40:00'))
check('the sweep rolls up a service still erring after 30 minutes, and tells the quiet one its Fixed',
      done, ['service:hook:rule2: Fixed sent', 'service:hook: roll-up told'])
s.set('inc', 'service:gone', {'open': True, 'kind': 'service', 'label': 'gone', 'first_at': '2026-10-10T00:00:00Z',
                               'last_at': '2026-10-10T00:00:00Z', 'revision': 'g1', 'unsent': 1, 'last_line': 'x'})
nf = OSError('404')
nf.response = Resp(404)
done = E.sweep(ctx(s, o, '2026-10-10T01:00:00', Google(serving=nf)))
check('  a revision that is no Cloud Run service (404): its Fixed stands, with the errors after the last message',
      ('service:gone: Fixed sent' in done, '1 more error(s) after the last message' in o.sent[-1][1]), (True, True))
check('same_revision: a failed read keeps the old Fixed', E.same_revision(ctx(s, o, '2026-10-10T00:00:00',
                                                                             Google(serving=OSError('x'))),
                                                                         {'revision': 'r', 'label': 'l'}), False)
E._FOLD['service:nope'] = {'since': at('2026-10-10T00:00:00'), 'n': 2, 'lines': ['a'], 'last_at': at('2026-10-10T00:00:00'),
                           'revision': ''}
E._FOLD['service:zero'] = {'since': at('2026-10-10T00:00:00'), 'n': 0, 'lines': [], 'last_at': at('2026-10-10T00:00:00'),
                           'revision': ''}
check('flush_folds: an empty fold and one whose incident is gone are dropped',
      (E.flush_folds(ctx(Store(), o, '2026-10-10T00:00:00')), E._FOLD), ([], {}))
check('fold: an old fold takes the normal path', (E._FOLD.update({'k': {'since': at('2026-10-10T00:00:00'), 'n': 0}}),
                                                  E.fold(ctx(Store(), o, '2026-10-10T00:05:00'), 'k', at('2026-10-10T00:05:00'),
                                                         'x'))[1], '')
E._FOLD.clear()
# A repeat after the fold minute writes the fold's counts in.
s, o = Store(), Outbox()
line = {'resource': {'type': 'cloud_run_revision', 'labels': {'service_name': 'site', 'revision_name': 'v1'}},
        'severity': 'ERROR', 'textPayload': 'boom'}
E.handle(dict(line, timestamp='2026-10-10T00:00:00Z'), ctx(s, o, '2026-10-10T00:00:00'))
E.handle(dict(line, timestamp='2026-10-10T00:00:10Z'), ctx(s, o, '2026-10-10T00:00:10'))
E.handle(dict(line, timestamp='2026-10-10T00:00:20Z'), ctx(s, o, '2026-10-10T00:00:20'))
said = E.handle(dict(line, timestamp='2026-10-10T00:02:00Z'), ctx(s, o, '2026-10-10T00:02:00'))
check('  a repeat after the fold minute writes the folded counts in',
      (said, s.d[('inc', 'service:site')]['count']), ('service:site: counted (3 since the last message)', 4))

# The sweep keeps one failing incident from stopping the rest.
s, o = Store(), Outbox()
s.set('inc', 'service:bad', {'open': True, 'kind': 'service', 'label': 'bad', 'held': True,
                             'last_at': '2026-10-09T00:00:00Z', 'hold_until': 'garbage'})
s.set('inc', 'job:other', {'open': True, 'kind': 'job'})
s.set('pend', 'old', {'sent': True, 'at': '2026-10-01T00:00:00Z'})
s.set('pend', 'young', {'sent': True, 'at': '2026-10-09T23:00:00Z'})
s.set('pend', 'badpend', {'at': 'garbage'})
s.set('pend', 'fresh', {'kind': 'job', 'first_at': '2026-10-09T23:59:00Z'})
done = E.sweep(ctx(s, o, '2026-10-10T00:00:00'))
check('the sweep: an unreadable incident and hold are logged, old holds dropped, young ones kept',
      (done, ('pend', 'old') in s.d, ('pend', 'young') in s.d), ([], False, True))
s, o = Store(), Outbox()
s.set('inc', 'service:aaa', {'open': True, 'kind': 'service', 'label': 'aaa', 'last_at': 'not a time'})
s.set('inc', 'service:quiet', {'open': True, 'kind': 'service', 'label': 'quiet', 'first_at': '2026-10-09T00:00:00Z',
                               'last_at': '2026-10-09T00:00:00Z'})
check('  an unreadable last_at is skipped, and the incident after it still gets its Fixed',
      E.sweep(ctx(s, o, '2026-10-10T00:00:00')), ['service:quiet: Fixed sent'])

# ---------------------------------------------------------------- tasks
task = {'resource': {'type': 'cloud_tasks_queue', 'labels': {'queue_id': 'tq'}}, 'severity': 'ERROR',
        'timestamp': '2026-10-10T00:00:00Z',
        'jsonPayload': {'task': 'projects/p/locations/r/queues/tq/tasks/send-1',
                        'attemptResponseLog': {'status': 'PERMISSION_DENIED', 'dispatchCount': 3,
                                               'targetAddress': 'POST https://run.googleapis.com/v2/projects/p/locations/r/jobs/send:run'}}}
s, o = Store(), Outbox()
said = E.handle(task, ctx(s, o, '2026-10-10T00:00:00'))
check('a task the queue gave up on is told once and kept (the positive case)',
      (said, o.sent[0][0], ' - PERMISSION_DENIED: the Cloud Run Job send would not start (3 attempt(s))' in o.sent[0][1],
       '(send-1, for a member)' in o.sent[0][1]),
      ('task:send-1: told', 'HOST: the thing broke (send-1, Sat 10/10/26 12:00 AM UTC)', True, True))
check('  told again: already told', E.handle(task, ctx(s, o, '2026-10-10T00:01:00')), 'task:send-1: already told')
check('  a retry still to come is ignored',
      E.handle(dict(task, jsonPayload=dict(task['jsonPayload'], attemptResponseLog={'retryTime': 'x', 'status': 'X'})),
               ctx(s, o, '2026-10-10T00:00:00')), 'send-1: not a last refused attempt: ignored')
check('  another queue is ignored', E.handle(dict(task, resource={'type': 'cloud_tasks_queue', 'labels': {}}),
                                             ctx(s, o, '2026-10-10T00:00:00')), 'the queue ? is not tq: ignored')

# ---------------------------------------------------------------- builds
build = {'id': 'b123456789', 'status': 'FAILURE', 'tags': ['api'], 'finishTime': '2026-10-10T00:00:00Z',
         'createTime': '2026-10-09T23:50:00Z', 'logUrl': 'https://build.example',
         'steps': [{'id': 'test', 'status': 'FAILURE'}, {'name': 'lint', 'status': 'SUCCESS'}],
         'failureInfo': {'detail': 'step test failed'}}
s, o = Store(), Outbox()
bline = {'resource': {'type': 'build', 'labels': {'build_id': 'b123456789'}}, 'textPayload': 'ERROR: x'}
said = E.handle(bline, ctx(s, o, '2026-10-10T00:01:00', Google(build=build, build_errors=['ERROR: x', 'ERROR: x'],
                                                                last_ok_build=at('2026-10-09T00:00:00'))))
check('a failed build is told once with its failing step (the positive case)',
      (said, o.sent[0][0], o.sent[0][1].split('\n')[:3], o.sent[0][2]),
      ('build-b123456789: told', 'HOST: the thing broke (Cloud Build api, Sat 10/10/26 12:00 AM UTC)',
       ['What broke: the thing (build b1234567, Sat 10/10/26 12:00 AM UTC). Step test failed: step test failed',
        ' - ERROR: x', 'Still fine: lint'], 'https://build.example'))
check('  told again: already told', E.handle(bline, ctx(s, o, '2026-10-10T00:02:00')), 'build-b123456789: already told or passed')
s, o = Store(), Outbox()
said = E.handle_build(ctx(s, o, '2026-10-10T00:01:00', Google(build=OSError('x'), build_errors=OSError('y'),
                                                               last_ok_build=OSError('z'))), 'b9', 'ERROR: it broke')
check('  an unreadable build is told from its line alone',
      (said, 'ERROR: it broke' in o.sent[0][1], 'none among the recent builds' in o.sent[0][1],
       'Still fine: no step passed' in o.sent[0][1]), ('build-b9: told', True, True, True))
s, o = Store(), Outbox()
check('  a passed build tells nothing', E.handle_build(ctx(s, o, '2026-10-10T00:00:00', Google(build={'status': 'SUCCESS'})), 'b1'),
      'build-b1: success, nothing to tell')
said = E.handle_build(ctx(s, o, '2026-10-10T00:00:00', Google(build={'status': 'WORKING'})), 'b2')
check('  a running build is held, and the sweep looks again', (said, s.d[('pend', 'build-b2')]['sent']),
      ('build-b2: working, held', False))
check('  the sweep finds it passed', E.sweep(ctx(s, o, '2026-10-10T00:10:00', Google(build={'status': 'CANCELLED'}))),
      ['build-b2: cancelled, nothing to tell'])

# ---------------------------------------------------------------- dead letters and incidents
rows = [{'published': '2026-10-10T00:00:00Z', 'payload': {'step': 'fetch', 'run': 'weekly', 'day': '10/9/26', 'src': 'w'}},
        {'published': '2026-10-10T00:00:01Z', 'payload': {'step': 'post', 'run': 'weekly', 'day': '10/9/26'}},
        {'published': '2026-10-10T00:00:02Z', 'payload': {'step': 'post', 'run': 'weekly', 'day': '10/9/26'}},
        {'published': '2026-10-10T00:00:03Z', 'payload': {'what': 'a vote'}, 'attributes': {'src': 'worker'}},
        {'published': '2026-10-10T00:00:04Z', 'payload': {'what': 'a vote'}},
        {'published': '2026-10-01T00:00:00Z', 'payload': {}},
        {'published': '2026-10-02T00:00:00Z', 'payload': {}}]
inc = {'incident': {'incident_id': 'i1', 'state': 'open', 'started_at': int(at('2026-10-10T00:05:00').timestamp()),
                    'observed_value': '7.000', 'resource': {'labels': {'topic_id': 'events-dead-letter'}},
                    'url': 'https://mon.example'}}
s, o = Store(), Outbox()
said = E.handle(inc, ctx(s, o, '2026-10-10T00:06:00', Google(dead=rows)))
body = o.sent[0][1]
check('a dead-letter incident is told once with what the messages were (the positive case)',
      (said.split(' (')[0], o.sent[0][0], ' - the fetch and post steps of weekly for 10/9/26: never ran (refused by w)' in body,
       ' - a vote (2 messages) (refused by worker)' in body, 'and 2 older messages still waiting' in body,
       '`run-dlq --queue q1 list`' in body, s.d[('inc', 'dead_letter:events-dead-letter')]['count']),
      ('incident-i1: told', 'HOST: the fetch and post steps of weekly for 10/9/26 did not run; a vote were given up on '
                            '(events-dead-letter, Sat 10/10/26 12:05 AM UTC)', True, True, True, True, 7))
check('  told again: already told', E.handle(inc, ctx(s, o, '2026-10-10T00:07:00')), 'incident-i1: already told')
closed = {'incident': {'incident_id': 'i1', 'state': 'closed', 'resource': {'labels': {'topic_id': 'events-dead-letter'}}}}
check('  its close is not told and closes the kept incident',
      (E.handle(closed, ctx(s, o, '2026-10-10T01:00:00')), s.d[('inc', 'dead_letter:events-dead-letter')]['open']),
      ('incident i1: closed, not told; dead_letter:events-dead-letter closed, its issue left open', False))
check('  a second close finds nothing open', E.close_dead_letter(ctx(s, o, '2026-10-10T01:00:00'), 'events-dead-letter', 'i1'), '')
s, o = Store(), Outbox()
inc2 = {'incident': {'state': 'open', 'condition_name': 'published to orders-dlq', 'observed_value': '1'}}
said = E.handle(inc2, ctx(s, o, '2026-10-10T00:06:00', Google(dead=OSError('x'))))
check('  a dead-letter topic named by its condition, its messages unread, one message',
      (said.split(' (')[0], 'not read here (OSError); the See it line below lists them.' in o.sent[0][1],
       'What broke: 1 message was given up on' in o.sent[0][1]), ('incident: told', True, True))
many = [{'published': '2026-10-10T00:00:00Z', 'payload': {'what': f'kind {i}'}} for i in range(10)]
got = E.given_up(many, at('2026-10-09T00:00:00'))
check('given_up: more than MAX_GIVEN_UP kinds are counted, the headline cut at three',
      (got['lines'][-1], got['headline']), (' - and 2 more kinds of message', 'kind 0, kind 1, kind 2 and more were given up on'))
check('given_up: one message was given up on', E.given_up([many[0]], at('2026-10-09T00:00:00'))['headline'],
      'kind 0 was given up on')
configure(dead_letter_command='')
subj, body, link = E.compose_dead_letter('', '', at('2026-10-10T00:00:00'), None, 'OSError')
check('compose_dead_letter: no topic, no count, no command',
      (subj, body.split('\n')[1], link), ('HOST: the thing broke (dead letter, Sat 10/10/26 12:00 AM UTC)',
                                          'What they were: not read here (OSError).', 'https://logs.example/dl'))
configure()
s, o = Store(), Outbox()
other = {'incident': {'incident_id': 'i9', 'state': 'OPEN', 'policy_name': 'Latency', 'summary': 'slow',
                      'documentation': {'content': 'Read the runbook.'}, 'started_at': 'bad', 'url': 'https://mon.example/i9'}}
said = E.handle(other, ctx(s, o, '2026-10-10T00:00:00'))
check('another policy is told in its own words',
      (said.split(' (')[0], o.sent[0], ('inc', 'dead_letter:') in s.d),
      ('incident-i9: told', ('HOST: Latency (Sat 10/10/26 12:00 AM UTC)', 'What broke: slow\nRead the runbook.',
                             'https://mon.example/i9'), False))
check('  a closed non-dead-letter incident is not told',
      E.handle({'incident': {'state': 'closed'}}, ctx(s, o, '2026-10-10T00:00:00')), 'incident ?: closed, not told')
check('_count: none, zero and a value', (E._count(None), E._count('0'), E._count('2.6')), ('', '', '3'))
check('is_dead_letter_topic: catalogued, named, neither',
      (E.is_dead_letter_topic('events-dead-letter'), E.is_dead_letter_topic('x-dlq'), E.is_dead_letter_topic('x')),
      (True, True, False))

# ---------------------------------------------------------------- handle's dispatch
c = ctx(Store(), Outbox(), '2026-10-10T00:00:00')
check('handle: a job audit entry that is no execution is ignored (the positive case of the dispatch)',
      E.handle({'resource': {'type': 'cloud_run_job', 'labels': {}}, 'logName': 'x/cloudaudit.googleapis.com',
                'protoPayload': {'resourceName': 'jobs/x'}}, c), 'a job event that is not an execution: ignored')
check('  an execution deleted at a redeploy is ignored',
      E.handle({'resource': {'type': 'cloud_run_job', 'labels': {}}, 'logName': 'x/cloudaudit.googleapis.com',
                'protoPayload': {'resourceName': 'x/executions/y', 'methodName': '/Jobs.ReplaceJob'}}, c),
      'an execution deleted at a redeploy: ignored')
check('  a scheduler line that is not an AttemptFinished is ignored',
      E.handle({'resource': {'type': 'cloud_scheduler_job', 'labels': {}}, 'jsonPayload': {}}, c),
      'a scheduler line that is not an AttemptFinished: ignored')
check('  another resource type is ignored', (E.handle({'resource': {'type': 'gce_instance'}}, c), E.handle({}, c)),
      ('resource type gce_instance: ignored', 'resource type ?: ignored'))

print(f'\n{len(fails)} failure(s)')
sys.exit(1 if fails else 0)
