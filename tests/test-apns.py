#!/usr/bin/env python3
"""chuang_platform_kit.apns: APNs' ES256 bearer and one push over HTTP/2 (SMADPickleBot #2841).

Pinned (the positive case first, offline, the transport a stand-in `post`):

- send: one POST to the production host's /3/device/<token> with the bearer, topic, push type, priority 10 and
  expiration 0, the payload as compact JSON; 200 is {status 200, reason '', gone False}
- token: an ES256 JWT the key's public half verifies, `iss` the team id and `iat` now, the key id in its header and
  no `exp` or `aud`
- live_activity_end: event end at now, dismissed now unless told, content-state only when given
- live_activity_update: event update at now with its content state, a stale date and an alert only when given; no
  content state is a ValueError
- refusals: 410 Unregistered and 400 BadDeviceToken are gone; 403 InvalidProviderToken and 429 are not; a body that
  is not JSON reads as no reason; the sandbox host on request
- a transport that raises is Refused naming the error alone, never the token, the address or the bearer

Run:  python -B tests/test-apns.py
"""
import os
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
sys.path.insert(0, os.path.join(ROOT, 'src'))

import jwt  # noqa: E402
from cryptography.hazmat.primitives import serialization  # noqa: E402
from cryptography.hazmat.primitives.asymmetric import ec  # noqa: E402

from chuang_platform_kit import apns as A  # noqa: E402

fails = []


def check(label, got, want):
    ok = got == want
    print(f"  {'PASS' if ok else 'FAIL'}  {label}")
    if not ok:
        print(f"        got  {got!r}\n        want {want!r}")
        fails.append(label)


KEY = ec.generate_private_key(ec.SECP256R1())
PEM = KEY.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()).decode()
DEVICE = 'ab' * 32


class Post:
    def __init__(self, status=200, text=''):
        self.status, self.text, self.calls = status, text, []

    def __call__(self, url, head, body, timeout):
        self.calls.append((url, head, body, timeout))
        return self.status, self.text


post = Post()
got = A.send(DEVICE, {'aps': {'event': 'end'}}, 'BEARER', 'com.example.app.push-type.liveactivity', 'liveactivity', post=post)
url, head, body, _t = post.calls[0]
check('the positive case: one POST to the production host with the headers and compact JSON; 200 is delivered',
      (url, head, body, got),
      (f'https://api.push.apple.com/3/device/{DEVICE}',
       {'authorization': 'bearer BEARER', 'apns-topic': 'com.example.app.push-type.liveactivity', 'apns-push-type': 'liveactivity',
        'apns-priority': '10', 'apns-expiration': '0'},
       b'{"aps":{"event":"end"}}', {'status': 200, 'reason': '', 'gone': False}))

bearer = A.token(PEM, ' KEY123 ', 'TEAM456', now=1_700_000_000)
claims = jwt.decode(bearer, KEY.public_key(), algorithms=['ES256'], options={'verify_iat': False})
check('token: ES256 the public key verifies, iss the team, iat now, kid in the header, no exp or aud',
      (claims, jwt.get_unverified_header(bearer)['kid'], jwt.get_unverified_header(bearer)['alg']),
      ({'iss': 'TEAM456', 'iat': 1_700_000_000}, 'KEY123', 'ES256'))

check('live_activity_end: ended now and dismissed now; a dismissal and a content state when given',
      (A.live_activity_end(now=100), A.live_activity_end(now=100, dismissal=160, content_state={'a': 1})),
      ({'aps': {'timestamp': 100, 'event': 'end', 'dismissal-date': 100}},
       {'aps': {'timestamp': 100, 'event': 'end', 'dismissal-date': 160, 'content-state': {'a': 1}}}))

check('live_activity_update: event update at now with the content state; a stale date and an alert only when given',
      (A.live_activity_update(now=100, content_state={'a': 1}),
       A.live_activity_update(now=100.9, content_state={'a': 1}, stale_date=400.2, alert={'title': 'T', 'body': 'B'})),
      ({'aps': {'timestamp': 100, 'event': 'update', 'content-state': {'a': 1}}},
       {'aps': {'timestamp': 100, 'event': 'update', 'content-state': {'a': 1}, 'stale-date': 400,
                'alert': {'title': 'T', 'body': 'B'}}}))


check('live_activity_start: event start at now with its type, attributes, content state and alert; a stale date only when given',
      (A.live_activity_start(now=100, attributes_type='LiveActivityAttributes', attributes={'url': 'x://g'},
                             content_state={'a': 1}, alert={'title': 'T', 'body': 'B'}),
       A.live_activity_start(now=100.9, attributes_type='T', content_state={'a': 1}, alert={'title': 'T'},
                             stale_date=400.2)['aps']['stale-date']),
      ({'aps': {'timestamp': 100, 'event': 'start', 'attributes-type': 'LiveActivityAttributes',
                'attributes': {'url': 'x://g'}, 'content-state': {'a': 1}, 'alert': {'title': 'T', 'body': 'B'}}},
       400))


def _raises(call):
    try:
        call()
    except ValueError as e:
        return str(e)
    return ''


check('live_activity_update: no content state is refused, since APNs refuses the push',
      (_raises(lambda: A.live_activity_update(now=100)), _raises(lambda: A.live_activity_update(now=100, content_state='x'))),
      ('a Live Activity update carries its content state',) * 2)
check('live_activity_start: no type, no content state or no alert is refused, since APNs refuses the start',
      (_raises(lambda: A.live_activity_start(now=1, content_state={}, alert={'title': 'T'})),
       _raises(lambda: A.live_activity_start(now=1, attributes_type='T', alert={'title': 'T'})),
       _raises(lambda: A.live_activity_start(now=1, attributes_type='T', content_state={}))),
      ('a Live Activity start names its attributes type', 'a Live Activity start carries its content state',
       'a Live Activity start carries the alert iOS requires'))

seen = [A.send(DEVICE, {}, 'B', 't', 'liveactivity', post=Post(status, text))
        for status, text in ((410, '{"reason":"Unregistered","timestamp":1}'), (400, '{"reason":"BadDeviceToken"}'),
                             (403, '{"reason":"InvalidProviderToken"}'), (429, '{"reason":"TooManyRequests"}'),
                             (500, 'not json'))]
check('refusals: 410 and BadDeviceToken gone; 403 and 429 not; a body that is not JSON reads as no reason',
      [(s['status'], s['reason'], s['gone']) for s in seen],
      [(410, 'Unregistered', True), (400, 'BadDeviceToken', True), (403, 'InvalidProviderToken', False),
       (429, 'TooManyRequests', False), (500, '', False)])

sandbox = Post()
A.send(DEVICE, {}, 'B', 't', 'alert', host='sandbox', priority=5, post=sandbox)
check('the sandbox host and a priority of 5 on request',
      (sandbox.calls[0][0].startswith('https://api.sandbox.push.apple.com/3/device/'), sandbox.calls[0][1]['apns-priority']),
      (True, '5'))


later = Post()
A.send(DEVICE, {}, 'B', 't', 'liveactivity', expiration=1_700_000_900, post=later)
check('an expiration on request, so a phone that is off gets the push when it is back', later.calls[0][1]['apns-expiration'], '1700000900')


def broken(url, head, body, timeout):
    raise ConnectionError(f'could not reach {url} with {head["authorization"]}')


try:
    A.send(DEVICE, {}, 'SECRETBEARER', 't', 'liveactivity', post=broken)
    said = 'sent'
except A.Refused as e:
    said = str(e)
check('a transport failure is Refused naming the error alone, never the token, address or bearer',
      (said, DEVICE in said, 'SECRETBEARER' in said), ('APNs not reached: ConnectionError', False, False))

# Broadcast channels (iOS 18; SMADPickleBot #3145): a card started by push can be redrawn and ended with no token of its own
asked = []


def apple(status, text='', head=None):
    def call(method, url, headers, body, timeout):
        asked.append((method, url, headers, body))
        return status, text, head or {}
    return call


made = A.create_channel('B', 'com.example.app', call=apple(201, '', {'apns-channel-id': 'Q2hhbg=='}))
sent = A.broadcast('B', 'com.example.app', made['channel'], A.live_activity_end(now=100), expiration=400.9, call=apple(200))
gone = A.delete_channel('B', 'com.example.app', made['channel'], call=apple(204))
check('the positive case: a channel is made, an end is broadcast to it with no device token, and it is deleted',
      (made, sent, gone, asked),
      ({'status': 201, 'reason': '', 'channel': 'Q2hhbg=='}, {'status': 200, 'reason': '', 'gone': False}, {'status': 204, 'reason': ''},
       [('POST', 'https://api-manage-broadcast.push.apple.com:2196/1/apps/com.example.app/channels', {'authorization': 'bearer B'},
         b'{"message-storage-policy":1,"push-type":"LiveActivity"}'),
        ('POST', 'https://api.push.apple.com/4/broadcasts/apps/com.example.app',
         {'authorization': 'bearer B', 'apns-channel-id': 'Q2hhbg==', 'apns-push-type': 'liveactivity', 'apns-priority': '10',
          'apns-expiration': '400'}, b'{"aps":{"timestamp":100,"event":"end","dismissal-date":100}}'),
        ('DELETE', 'https://api-manage-broadcast.push.apple.com:2196/1/apps/com.example.app/channels',
         {'authorization': 'bearer B', 'apns-channel-id': 'Q2hhbg=='}, None)]))
check('a start names its channel, and carries no such key without one',
      [A.live_activity_start(now=1, attributes_type='T', content_state={}, alert={'title': 'T'}, **k)['aps'].get('input-push-channel')
       for k in ({'channel': 'Q2hhbg=='}, {})], ['Q2hhbg==', None])
check('the list of channels; none on a refusal, with Apple\'s reason',
      (A.channels('B', 'a', call=apple(200, '{"channels":["x"]}')), A.channels('B', 'a', call=apple(400, '{"reason":"BroadcastFeatureNotEnabled"}'))),
      ({'status': 200, 'reason': '', 'channels': ['x']}, {'status': 400, 'reason': 'BroadcastFeatureNotEnabled', 'channels': []}))
check('a refused channel has no id; a broadcast to a channel Apple does not know is gone; the sandbox and an unstored channel on request',
      (A.create_channel('B', 'a', call=apple(400, '{"reason":"CannotCreateChannelConfig"}', {'apns-channel-id': 'no'})),
       A.broadcast('B', 'a', 'x', {}, call=apple(400, '{"reason":"ChannelNotRegistered"}'))['gone'],
       A.create_channel('B', 'a', stored=False, host='sandbox', call=apple(201, '', {'Apns-Channel-Id': 'y'}))['channel'],
       asked[-1][1:2] + asked[-1][3:]),
      ({'status': 400, 'reason': 'CannotCreateChannelConfig', 'channel': ''}, True, 'y',
       ('https://api-manage-broadcast.sandbox.push.apple.com:2195/1/apps/a/channels', b'{"message-storage-policy":0,"push-type":"LiveActivity"}')))


def cut(*a):
    raise TimeoutError('SECRETBEARER')


try:
    A.broadcast('SECRETBEARER', 'a', 'x', {}, call=cut)
    said = 'sent'
except A.Refused as e:
    said = str(e)
check('a channel request that could not be made is Refused, naming the error alone', said, 'APNs not reached: TimeoutError')

print(f"\n{len(fails)} failure(s)")
sys.exit(1 if fails else 0)
