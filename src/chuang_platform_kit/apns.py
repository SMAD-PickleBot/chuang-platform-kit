"""Apple Push Notification service, token-based: the ES256 bearer an APNs auth key (.p8) signs, and one push sent over
HTTP/2, which is the only protocol APNs accepts (SMADPickleBot #2841: a Live Activity's end at its game's end; Expo's
push service sends no Live Activity push, so a host that needs one speaks to APNs itself).

    bearer = apns.token(key_p8, key_id, team_id)                       # good for up to an hour; keep it for 50 minutes
    got = apns.send(device_token, apns.live_activity_end(), bearer,
                    topic='<bundle id>.push-type.liveactivity', push_type='liveactivity')
    if got['gone']: ...                                               # forget the token: APNs will never take it again

`send` answers {status, reason, gone} and never raises for APNs' own refusals: a status other than 200 carries Apple's
`reason` (BadDeviceToken, Unregistered, ExpiredToken, TooManyProviderTokenUpdates, ...), and `gone` says the token can
never be delivered to. A request that could not be made at all raises Refused with the error's name. Neither the key,
the bearer nor the device token is ever in a message.

The signer is PyJWT with cryptography and the transport httpx with HTTP/2 (`pip install chuang-platform-kit[apns]`),
each imported when first used; `post` replaces the transport in a suite.
"""
import json
import threading
import time

HOSTS = {'production': 'https://api.push.apple.com', 'sandbox': 'https://api.sandbox.push.apple.com'}
TOKEN_SECONDS = 50 * 60   # Apple refuses a bearer over an hour old and one refreshed more often than every 20 minutes
TIMEOUT = 10
GONE_REASONS = frozenset({'BadDeviceToken', 'Unregistered', 'ExpiredToken'})   # the token itself will never be taken
_CLIENT = {}
_LOCK = threading.Lock()


class Refused(Exception):
    """A push that could not be made at all (no connection, a timeout, no HTTP/2 transport): the error's name alone."""


def token(key: str, key_id: str, team_id: str, now=None) -> str:
    """APNs' bearer: an ES256 JWT signed with the auth key's .p8, `iss` the team id and `iat` now, the key id in its
    header. APNs takes it for an hour; a host keeps one for TOKEN_SECONDS and signs a new one after."""
    try:
        import jwt
    except ImportError as e:   # pragma: no cover - the extra is not installed
        raise ImportError('chuang_platform_kit.apns needs PyJWT with cryptography: pip install chuang-platform-kit[apns]') from e
    now = int(now if now is not None else time.time())
    return jwt.encode({'iss': team_id.strip(), 'iat': now}, key, algorithm='ES256', headers={'kid': key_id.strip()})


def live_activity_end(now=None, dismissal=None, content_state: dict = None) -> dict:
    """The payload that ends a Live Activity: `event` end at `now` (epoch seconds), gone from the lock screen at
    `dismissal` (now when not given), with the activity's final `content_state` when the app's attributes want one."""
    now = int(now if now is not None else time.time())
    aps = {'timestamp': now, 'event': 'end', 'dismissal-date': int(dismissal if dismissal is not None else now)}
    if content_state is not None:
        aps['content-state'] = content_state
    return {'aps': aps}


def live_activity_update(now=None, content_state: dict = None, stale_date=None, alert: dict = None) -> dict:
    """The payload that redraws a Live Activity while its app is closed: `event` update at `now` (epoch seconds) with
    the activity's new `content_state`, which APNs requires (ValueError without one). `stale_date` (epoch seconds) is
    when the system should show the activity as out of date; `alert` ({title, body}) lights the phone up and is
    left out by default, so an update is silent. The `event: update` twin of live_activity_end (0.65.0)."""
    if not isinstance(content_state, dict):
        raise ValueError('a Live Activity update carries its content state')
    aps = {'timestamp': int(now if now is not None else time.time()), 'event': 'update', 'content-state': content_state}
    if stale_date is not None:
        aps['stale-date'] = int(stale_date)
    if alert:
        aps['alert'] = dict(alert)
    return {'aps': aps}


def live_activity_start(now=None, attributes_type: str = '', attributes: dict = None, content_state: dict = None,
                        alert: dict = None, stale_date=None) -> dict:
    """The payload that starts a Live Activity on a phone whose app is closed (iOS 17.2 push-to-start), sent to the
    app's push-to-start token: `event` start at `now` (epoch seconds), the activity's `attributes_type` (its Swift
    ActivityAttributes type's name) and static `attributes`, its first `content_state`, and the `alert` ({title, body})
    iOS requires for a start; `stale_date` (epoch seconds) when given. ValueError without a type, a content state or an
    alert (0.66.0)."""
    if not attributes_type:
        raise ValueError('a Live Activity start names its attributes type')
    if not isinstance(content_state, dict):
        raise ValueError('a Live Activity start carries its content state')
    if not alert:
        raise ValueError('a Live Activity start carries the alert iOS requires')
    aps = {'timestamp': int(now if now is not None else time.time()), 'event': 'start',
           'attributes-type': attributes_type, 'attributes': dict(attributes or {}),
           'content-state': content_state, 'alert': dict(alert)}
    if stale_date is not None:
        aps['stale-date'] = int(stale_date)
    return {'aps': aps}


def headers(bearer: str, topic: str, push_type: str, priority: int = 10, expiration: int = 0) -> dict:
    """The request's headers: the bearer, the topic (a Live Activity's is `<bundle id>.push-type.liveactivity`), the
    push type, the priority (10 at once, 5 when the device chooses) and the expiration (0: one try, never stored)."""
    return {'authorization': f'bearer {bearer}', 'apns-topic': topic, 'apns-push-type': push_type,
            'apns-priority': str(priority), 'apns-expiration': str(expiration)}


def _http2_post(url: str, head: dict, body: bytes, timeout: int):
    """One POST over HTTP/2 on a client kept for the process (APNs wants one connection reused): (status, body text)."""
    try:
        import httpx
    except ImportError as e:   # pragma: no cover - the extra is not installed
        raise ImportError('chuang_platform_kit.apns needs httpx with HTTP/2: pip install chuang-platform-kit[apns]') from e
    with _LOCK:
        client = _CLIENT.get('c')
        if client is None:
            client = _CLIENT['c'] = httpx.Client(http2=True, timeout=timeout)
    got = client.post(url, headers=head, content=body)
    return got.status_code, got.text


def send(device_token: str, payload: dict, bearer: str, topic: str, push_type: str, priority: int = 10,
         host: str = 'production', post=None, timeout: int = TIMEOUT) -> dict:
    """One push to one device token: {status, reason, gone}. 200 is delivered to APNs ({reason: ''}); any other status
    carries Apple's own `reason`, and `gone` is true when the token can never be taken again (410, or a reason in
    GONE_REASONS). Refused, with the error's name alone, when the request could not be made."""
    url = f"{HOSTS[host]}/3/device/{device_token}"
    body = json.dumps(payload, separators=(',', ':')).encode('utf-8')
    try:
        status, text = (post or _http2_post)(url, headers(bearer, topic, push_type, priority), body, timeout)
    except ImportError:
        raise
    except Exception as e:   # noqa: BLE001 - a transport failure is named, never with the token or the address
        raise Refused(f'APNs not reached: {type(e).__name__}') from None
    reason = ''
    if status != 200:
        try:
            reason = str((json.loads(text or '{}') or {}).get('reason') or '')
        except ValueError:
            reason = ''
    return {'status': int(status), 'reason': reason, 'gone': status == 410 or reason in GONE_REASONS}
