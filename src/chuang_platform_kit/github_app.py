"""A GitHub App's installation tokens: what a pipeline writes to GitHub with, so its work shows as the App, never as a
person (0.56.0; SMAD PickleBot #1280, Gene 11/9/26: "things wrote by sessions ... get confused as comments by me").

GitHub's flow, as its docs give it: the App signs an RS256 JWT with its private key (issued 60 s back for clock drift,
9 minutes long, 10 at most), looks up the installation on an account (`GET /orgs/{owner}/installation`, else
`/users/{owner}/installation`), and trades the JWT for an installation token (`POST
/app/installations/{id}/access_tokens`), good for one hour. Writes with it are attributed to `<app-slug>[bot]`, and
the installation has its own rate limit, which the kit's throttle keeps in its own lane (github.lane_of).

    from chuang_platform_kit import github_app
    tok = github_app.token('SMAD-PickleBot')     # '' when this process is given no App

The App is the process's own configuration (twelve-factor III): `GH_APP_ID` (GitHub refuses Variable names starting
GITHUB_) and `GITHUB_APP_PRIVATE_KEY` (the PEM, mounted from the secret manager) in the environment, and
`GH_APP_OWNER`, the account the installation is on, as token()'s default. A desktop session has none of them, so it
keeps its person's own sign-in. A token is kept per owner until 5 minutes before it ends. PyJWT with cryptography signs
the JWT (`pip install chuang-platform-kit[github-app]`), imported only when a token is minted; a process without it
signs through the `openssl` command instead (0.58.0, openssl_jwt). Nothing here prints or logs a key or a token.
"""
import calendar
import os
import threading
import time

from . import github

ID_ENV, KEY_ENV, OWNER_ENV = 'GH_APP_ID', 'GITHUB_APP_PRIVATE_KEY', 'GH_APP_OWNER'
JWT_SECONDS = 540           # 9 minutes: GitHub takes 10 at most
EARLY = 300                 # a kept token is minted again 5 minutes before it ends
_lock = threading.Lock()
_kept = {}                  # owner -> (token, epoch seconds it ends)
_now = time.time            # the clock, a seam for the suite


def configured(env=None) -> bool:
    """True when this process is given an App: its id and its private key in the environment."""
    env = os.environ if env is None else env
    return bool((env.get(ID_ENV) or '').strip() and (env.get(KEY_ENV) or '').strip())


def app_jwt(pem: str, app_id: str, now=None) -> str:
    """The App's RS256 JWT: issued 60 s back, JWT_SECONDS long, its issuer the App's id. Signed by PyJWT when the
    process has it, else by the `openssl` command (openssl_jwt), so a build step or an image without the extra can
    still write as the App."""
    at = int(now if now is not None else _now())
    claims = {'iat': at - 60, 'exp': at + JWT_SECONDS, 'iss': str(app_id)}
    try:
        import jwt   # PyJWT with cryptography (the github-app extra)
    except ImportError:
        return openssl_jwt(pem, claims)
    return jwt.encode(claims, pem, algorithm='RS256')


def openssl_jwt(pem: str, claims: dict, run=None) -> str:
    """`claims` as an RS256 JWT signed by `openssl dgst -sha256 -sign`, for a process with no PyJWT (0.58.0: a Cloud
    Build step on Google's SDK image, a job image built without the github-app extra). The key goes to openssl in a
    file only this user can read, inside a private temporary folder that is removed after; it is never on a command
    line and never in an error. RuntimeError when there is no openssl or it cannot sign with the key."""
    import base64
    import json
    import subprocess
    import tempfile

    def b64(raw: bytes) -> str:
        return base64.urlsafe_b64encode(raw).rstrip(b'=').decode('ascii')
    head = b64(json.dumps({'alg': 'RS256', 'typ': 'JWT'}, separators=(',', ':')).encode('utf-8'))
    body = b64(json.dumps(claims, separators=(',', ':')).encode('utf-8'))
    signing = f'{head}.{body}'.encode('ascii')
    with tempfile.TemporaryDirectory() as folder:   # 0700 on POSIX
        path = os.path.join(folder, 'app.pem')
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, 'w', encoding='ascii', newline='\n') as f:
            f.write(pem if pem.endswith('\n') else pem + '\n')
        try:
            done = (run or subprocess.run)(['openssl', 'dgst', '-sha256', '-sign', path], input=signing,
                                           capture_output=True, timeout=20)
        except FileNotFoundError:
            raise RuntimeError('the App JWT cannot be signed here: neither PyJWT nor the openssl command is '
                               'installed') from None
        except subprocess.TimeoutExpired:
            raise RuntimeError('the App JWT cannot be signed here: openssl did not answer in 20 s') from None
    if done.returncode != 0 or not done.stdout:
        raise RuntimeError(f'the App JWT cannot be signed here: openssl refused the key (exit {done.returncode})')
    return f'{head}.{body}.{b64(done.stdout)}'


def installation_id(app_token: str, owner: str, opener=None) -> int:
    """The App's installation on `owner`, an organization or a user; GitHubError 404 when it is installed on neither."""
    try:
        return int(github.get(app_token, f'/orgs/{owner}/installation', opener=opener)['id'])
    except github.GitHubError as e:
        if e.status != 404:
            raise
    return int(github.get(app_token, f'/users/{owner}/installation', opener=opener)['id'])


RETRY_WAIT = 1.0   # seconds before the one second try of a mint GitHub could not answer


def _once_more(call, sleep=None):
    """`call()`, tried once more after RETRY_WAIT when GitHub could not answer it (a 5xx, or no answer at all): every
    write a process makes as the App waits on this token, and one 502 on it failed a whole hourly sweep. A refusal
    (a 4xx: a wrong key, an App not installed) and a spent quota are raised at once."""
    try:
        return call()
    except github.RateLimited:
        raise
    except github.GitHubError as e:
        if e.status and e.status < 500:
            raise
    (sleep or time.sleep)(RETRY_WAIT)
    return call()


def mint(owner: str, app_id: str, pem: str, opener=None, now=None, sleep=None) -> tuple:
    """(token, epoch seconds it ends) for the App's installation on `owner`, minted now. A request GitHub could not
    answer (a 5xx or no answer) is made once more after a second; a refusal raises at once."""
    at = now if now is not None else _now()
    signed = app_jwt(pem, app_id, at)
    inst = _once_more(lambda: installation_id(signed, owner, opener), sleep)
    _, got = _once_more(
        lambda: github.request(signed, 'POST', f'/app/installations/{inst}/access_tokens', {}, opener), sleep)
    ends = at + 3600
    try:   # GitHub's own end, "2026-11-27T14:52:00Z"; an hour from now when it cannot be read
        ends = calendar.timegm(time.strptime(got['expires_at'], '%Y-%m-%dT%H:%M:%SZ'))
    except (KeyError, TypeError, ValueError):
        pass
    return got['token'], ends


def token(owner: str = '', env=None, opener=None) -> str:
    """The App's installation token on `owner` (GH_APP_OWNER by default), kept until EARLY seconds before it ends; ''
    when the process is given no App or no owner. A refused mint raises GitHubError: a misconfigured App is loud."""
    env = os.environ if env is None else env
    owner = owner or (env.get(OWNER_ENV) or '').strip()
    if not owner or not configured(env):
        return ''
    now = _now()
    with _lock:
        kept = _kept.get(owner)
        if kept and kept[1] - EARLY > now:
            return kept[0]
    pem = env[KEY_ENV].strip().replace('\\n', '\n')   # a key pasted on one line keeps its line breaks
    tok, ends = mint(owner, env[ID_ENV].strip(), pem, opener, now)
    with _lock:
        _kept[owner] = (tok, ends)
    return tok


def forget() -> None:
    """Drop every kept token (a suite's seam, and a process that rotated the key)."""
    with _lock:
        _kept.clear()
