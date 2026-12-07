"""The client of the host's own WhatsApp gateway (wa-gateway/ in this repository: Baileys behind a small REST
API): send, read a group, poll the link's state, retry a connect timeout, never log the URL (the token is in
its path). Every call goes to the address in WA_GATEWAY_URL; callers supply the gateway's instance id and token.

The REST paths and JSON are the ones GREEN-API's hosted service used, which the gateway was written to answer
(SMADPickleBot #2867), and this module was named `greenapi` until 0.64.0. Nothing here calls GREEN-API.
"""

import logging
import time

from .lazy_import import lazy

requests = lazy('requests')   # imported on the first call (lazy_import.py)

logger = logging.getLogger(__name__)

# The one host every call goes to (0.62.0): WA_GATEWAY_URL, the self-hosted wa-gateway (wa-gateway/ here) that speaks
# GREEN-API's REST shapes. There is no default and no fallback to GREEN-API's own hosts: a linked device reads every
# chat on the account, and GREEN-API carries it through its proxy (SMADPickleBot #2881; Gene, 12/5/26: "Do not write
# fallback code that not only did I not ask for, but explicitly said I want to get out of").
API_URL_ENV = "WA_GATEWAY_URL"


class NoApiUrl(RuntimeError):
    """WA_GATEWAY_URL is not set, so no call is made: there is no default host to fall back to."""
REQUEST_TIMEOUT = 10
_SESSION = []   # the one kept-alive session, made on first use


def _session():
    """The module's one requests.Session (SMADPickleBot #664): a warm process reuses its TLS connection to the instance
    host (362 ms off a warm send, measured), and the adapter's own retries are off (max_retries=0), so call_api's
    connect_retries loop stays the only retry budget and an outage still fails inside the caller's timeout."""
    if not _SESSION:
        s = requests.Session()
        adapter = requests.adapters.HTTPAdapter(pool_connections=4, pool_maxsize=8, max_retries=0)
        s.mount('https://', adapter)
        s.mount('http://', adapter)
        _SESSION.append(s)
    return _SESSION[0]


def api_host(instance_id: str, env=None) -> str:
    """The API host every call goes to: the WA_GATEWAY_URL variable of `env` (the process environment when None),
    without a trailing slash. Unset or blank raises NoApiUrl: no GREEN-API host is ever chosen by default (0.62.0;
    until then an unset variable meant https://<first four digits of the instance id>.api.greenapi.com).
    `instance_id` is kept for the callers' signature and names nothing."""
    import os
    host = ((env if env is not None else os.environ).get(API_URL_ENV) or '').strip().rstrip('/')
    if not host:
        raise NoApiUrl(f"{API_URL_ENV} is not set: no WhatsApp gateway to call, and no default host")
    return host


def get_api_url(instance_id: str, api_token: str, method: str) -> str:
    """Build a gateway endpoint URL on the instance's own host (api_host()).

    Args:
        instance_id: the gateway instance ID
        api_token: the gateway API token
        method: API method name (e.g., "sendMessage", "getGroupData")

    Returns:
        Full URL string
    """
    return f"{api_host(instance_id)}/waInstance{instance_id}/{method}/{api_token}"


def get_state_instance(instance_id: str, api_token: str,
                       timeout: int = REQUEST_TIMEOUT) -> dict | None:
    """Ask the gateway whether the WhatsApp instance is still authorized.

    Returns the raw response -- `stateInstance` plus, when WhatsApp itself has
    applied a temporary restriction, `suspendedUntil`. **None means "could not
    ask", never "healthy"**: the caller has to be able to tell an unreachable
    API from an authorized instance, which is the whole difference between a
    monitor and a decoration.

    A GET, not call_api(). getStateInstance is a GET endpoint, and the first
    caller of this check -- wa_gateway-watch.yml, a workflow retired 2026-09-19
    PT once the keepalive poll had replaced it -- curled it that way.

    The URL carries the API token as a path segment. Nothing here logs it, and
    an exception that quotes it (requests does) is scrubbed on the way out by
    shared/redact.py in every log formatter, email sender and issue path.

    LOGS A FAILED CALL AT WARNING, NOT ERROR -- the one place in this module
    that does. ERROR is the page here: a GCP log-based policy emails Gene on
    every ERROR line from the four functions. This function returns None so that
    its CALLER decides what a failed read means, and only the caller can: a
    single 10s ReadTimeout on one poll is not an outage, the same timeout still
    standing 15 minutes later is. _poll_instance_state() makes that call and
    logs the ERROR when it is earned. Logging ERROR here as well paged Gene
    three times in September 2026 for three isolated timeouts -- twice for each,
    since this line and the caller's both fired on the same event.
    """
    try:
        url = get_api_url(instance_id, api_token, 'getStateInstance')
        resp = _session().get(url, timeout=timeout)
        if resp.status_code == 200:
            return resp.json()
        body = (resp.text or "").strip()[:300]
        hint = ""
        if resp.status_code in (401, 403) and not (instance_id and api_token):
            hint = " — instance_id/api_token are empty, so this call was unauthenticated"
        logger.warning(f"getStateInstance returned {resp.status_code}: {body}{hint}")
        return None
    except Exception as e:
        logger.warning(f"Error calling getStateInstance: {type(e).__name__}: {e}")
        return None


CONNECT_BACKOFF_SECONDS = 5


def post(instance_id: str, api_token: str, method: str, payload: dict = None, timeout=REQUEST_TIMEOUT,
         connect_retries: int = 0, status_retries: int = 0) -> requests.Response:
    """One POST to a gateway method, the Response as it came (0.28.0, SMADPickleBot #1064): `timeout` requests' own
    (a number, or a (connect, read) pair); a CONNECT timeout retried `connect_retries` times, CONNECT_BACKOFF_SECONDS then
    twice that apart (the request never reached the gateway, so repeating it cannot do anything twice), the last one raised;
    a read timeout never retried and raised as it came (the request may have landed); a 429 or 5xx answer asked again
    `status_retries` times the same way, the last answer returned. Each retry is a WARNING naming the method, never the URL
    (the token is a path segment in it). `call_api` is this with the JSON read and the ERROR on a refusal; a caller that
    keeps its own status handling and pages once per lost message (SMADPickleBot's WhatsApp sender) takes this."""
    url = get_api_url(instance_id, api_token, method)
    for status_attempt in range(status_retries + 1):
        for attempt in range(connect_retries + 1):
            try:
                resp = _session().post(url, json=payload or {}, timeout=timeout)
                break
            except requests.exceptions.ConnectTimeout:
                if attempt == connect_retries:
                    raise
                # Never log the URL -- the API token is a path segment in it.
                logger.warning(f"{method}: connect timeout (attempt {attempt + 1} of {connect_retries + 1}); "
                               f"retrying in {CONNECT_BACKOFF_SECONDS * (attempt + 1)}s")
                time.sleep(CONNECT_BACKOFF_SECONDS * (attempt + 1))
        if not (resp.status_code == 429 or resp.status_code >= 500) or status_attempt == status_retries:
            break
        logger.warning(f"{method}: HTTP {resp.status_code} (retry {status_attempt + 1} of {status_retries}); "
                       f"retrying in {CONNECT_BACKOFF_SECONDS * (status_attempt + 1)}s")
        time.sleep(CONNECT_BACKOFF_SECONDS * (status_attempt + 1))
    return resp


def call_api(instance_id: str, api_token: str, method: str,
             payload: dict = None, timeout: int = REQUEST_TIMEOUT,
             connect_retries: int = 0, status_retries: int = 0) -> dict | None:
    """Call a gateway endpoint: `post` with the JSON read and the ERROR on a refusal.

    Args:
        instance_id: the gateway instance ID
        api_token: the gateway API token
        method: API method name (e.g., "sendMessage", "getGroupData")
        payload: JSON body to send (default: empty dict)
        timeout: Request timeout in seconds
        connect_retries: extra attempts after a CONNECT timeout only, 5s then
            10s apart. A connect timeout means the request never reached
            the gateway, so repeating it cannot do anything twice; a read
            timeout is never retried. Off (0) by default: only read-only
            callers opt in (the member sync's get_group_data). A single 10s connect timeout
            failed the 9/29 1:55 PM PT sync-members run, which since a9873cf
            fails the run on any error and so emailed Gene.
        status_retries: extra attempts after a 429 or 5xx answer, 5s then 10s
            apart (0.27.0): the gateway refused the request, so repeating it cannot
            post twice. For a sender that must get out when nothing else can (an
            alarm). Off (0) by default.

    Returns:
        Response JSON dict on success, None on error
    """
    try:
        resp = post(instance_id, api_token, method, payload, timeout, connect_retries, status_retries)
        if resp.status_code == 200:
            return resp.json()
        else:
            # Include the response body. The status code alone hid the cause of
            # every failed archive removal: picklebot was deployed without
            # WA_GATEWAY_INSTANCE/API_TOKEN and got a bare 403 from
            # removeGroupParticipant, which read as "GREEN-API refused" rather
            # than "we sent no credentials".
            #
            # Never log the URL -- the API token is a path segment in it.
            body = (resp.text or "").strip()[:300]
            hint = ""
            if resp.status_code in (401, 403) and not (instance_id and api_token):
                hint = " — instance_id/api_token are empty, so this call was unauthenticated"
            logger.error(f"{method} returned {resp.status_code}: {body}{hint}")
            return None
    except Exception as e:
        logger.error(f"Error calling {method}: {e}")
        return None


# --- Group helpers ---

def get_group_data(instance_id: str, api_token: str, group_id: str,
                   connect_retries: int = 0) -> dict | None:
    """Fetch group data including participants and admin status.

    `connect_retries` passes to call_api(): a read is safe to repeat after a
    connect timeout. The CLI member sync asks for 2; the Cloud Functions'
    callers (the vote webhook's admin check, picklebot's participant read)
    keep 0, since two retries can add ~35s (45s in all) against a 60s function timeout.

    Returns:
        Group data dict with 'participants' list, or None on error.
        Each participant has: id, isAdmin, isSuperAdmin
    """
    return call_api(instance_id, api_token, "getGroupData", {"groupId": group_id},
                    connect_retries=connect_retries)


def get_group_description(instance_id: str, api_token: str,
                          group_id: str) -> str | None:
    """Fetch a group's description — the text WhatsApp shows under Group Info.

    This is the master copy of the welcome text: it is what 45 members actually
    read, it is edited by hand in WhatsApp, and the gateway exposes no method to
    write it (checked again 2026-08-30 PT — getGroupData returns `description`,
    but UpdateGroupSettings only carries two permission booleans and
    UpdateGroupName sets the subject). So the DM follows the group, not the
    other way round.

    Returns:
        The description, or None when the call fails or the group has none.
        None means "could not read", so callers fall back rather than sending
        an empty welcome — never treat it as an empty description.
    """
    data = get_group_data(instance_id, api_token, group_id)
    if not data:
        return None
    desc = (data.get('description') or '').strip()
    return desc or None


def get_group_admin_ids(instance_id: str, api_token: str, group_id: str) -> set:
    """Get the set of phone IDs that are admins of a WhatsApp group.

    Returns:
        Set of admin phone IDs (e.g., {"16265551234@c.us", "16265555678@c.us"})
    """
    data = get_group_data(instance_id, api_token, group_id)
    if not data:
        return set()
    admins = set()
    for p in data.get('participants', []):
        if p.get('isAdmin') or p.get('isSuperAdmin'):
            admins.add(p['id'])
    return admins


def get_group_participant_ids(instance_id: str, api_token: str, group_id: str) -> set:
    """Get the set of chat IDs currently in a WhatsApp group.

    Returns:
        Set of participant chat IDs, or an empty set if the lookup fails.
        Callers must treat an empty set as "unknown", not "empty group".
    """
    data = get_group_data(instance_id, api_token, group_id)
    if not data:
        return set()
    return {p['id'] for p in data.get('participants', []) if p.get('id')}


def remove_group_participant(instance_id: str, api_token: str, group_id: str,
                             participant_chat_id: str) -> dict | None:
    """Remove a participant from a WhatsApp group.

    Args:
        group_id: WhatsApp group ID (e.g., "120363...@g.us")
        participant_chat_id: Participant's chat ID (e.g., "12345678901@c.us")

    NOTE: The gateway returns {"removeParticipant": true} even when the number was
    never in the group, so the flag is NOT proof of removal. Verify against
    get_group_participant_ids() before reporting success.

    Returns:
        Response dict on success, None on error.
    """
    return call_api(instance_id, api_token, "removeGroupParticipant", {
        "groupId": group_id,
        "participantChatId": participant_chat_id
    })


# --- Chat helpers ---

def get_chat_history(instance_id: str, api_token: str, chat_id: str,
                     count: int = 100) -> list | None:
    """Fetch recent chat messages.

    Args:
        instance_id: the gateway instance ID
        api_token: the gateway API token
        chat_id: WhatsApp chat ID (group or DM)
        count: Number of messages to retrieve (default: 100)

    Returns:
        List of message dicts, or None on error
    """
    result = call_api(instance_id, api_token, "getChatHistory",
                      {"chatId": chat_id, "count": count})
    # getChatHistory returns a list directly, not a dict
    return result


# --- Message sending helpers ---

def send_message(instance_id: str, api_token: str, chat_id: str,
                 message: str, timeout: int = REQUEST_TIMEOUT) -> dict | None:
    """Send a text message via the gateway.

    Returns:
        Response dict on success, None on error
    """
    return call_api(instance_id, api_token, "sendMessage",
                    {"chatId": chat_id, "message": message}, timeout=timeout)


def send_poll(instance_id: str, api_token: str, chat_id: str,
              question: str, options: list, multiple_answers: bool = True,
              timeout: int = REQUEST_TIMEOUT) -> dict | None:
    """Create a poll via the gateway.

    Args:
        options: List of option name strings (will be wrapped in {"optionName": ...})
    """
    poll_options = [{"optionName": opt} for opt in options]
    return call_api(instance_id, api_token, "sendPoll", {
        "chatId": chat_id,
        "message": question,
        "options": poll_options,
        "multipleAnswers": multiple_answers
    }, timeout=timeout)


def send_file_by_url(instance_id: str, api_token: str, chat_id: str,
                     file_url: str, caption: str = "", filename: str = "image.jpg",
                     timeout: int = 60) -> dict | None:
    """Send a file by URL via the gateway."""
    return call_api(instance_id, api_token, "sendFileByUrl", {
        "chatId": chat_id,
        "urlFile": file_url,
        "fileName": filename,
        "caption": caption
    }, timeout=timeout)


REACTION_METHOD = "sendReaction"


def reaction_payload(chat_id: str, message_id: str, emoji: str = "") -> dict:
    """The body of the gateway's sendReaction (0.33.0): the instance's own reaction `emoji` on the message `message_id`
    in `chat_id`, '' to take it off. One reaction an account on a message is WhatsApp's rule, so the newest replaces
    the last. For a host that posts through `post` itself (its own status handling); `send_reaction` is the call."""
    return {"chatId": chat_id, "idMessage": message_id, "reaction": emoji or ""}


def send_reaction(instance_id: str, api_token: str, chat_id: str, message_id: str, emoji: str = "",
                  timeout: int = REQUEST_TIMEOUT) -> dict | None:
    """Put the instance's reaction on a message, or take it off with '' (the gateway sendReaction, 0.33.0).

    Returns:
        Response dict on success, None on error
    """
    return call_api(instance_id, api_token, REACTION_METHOD, reaction_payload(chat_id, message_id, emoji),
                    timeout=timeout)


EDIT_METHOD = "editMessage"

# WhatsApp's own limit on an edit (0.57.0): 15 minutes after the message was sent. An edit asked for later is
# accepted by GREEN-API and then reported as not made, so a host counts the window itself before it asks.
EDIT_WINDOW_SECONDS = 15 * 60


def edit_payload(chat_id: str, message_id: str, text: str) -> dict:
    """The body of the gateway's editMessage (0.57.0): the new words `text` for the message `message_id` in `chat_id`.
    Only a message the instance itself sent through the API can be edited, words only (no picture or caption), and
    only within EDIT_WINDOW_SECONDS of its sending. For a host that posts through `post` itself (its own status
    handling); `edit_message` is the call."""
    return {"chatId": chat_id, "idMessage": message_id, "message": text}


def edit_message(instance_id: str, api_token: str, chat_id: str, message_id: str, text: str,
                 timeout: int = REQUEST_TIMEOUT) -> dict | None:
    """Change the words of a message the instance sent itself (the gateway editMessage, 0.57.0). WhatsApp makes the
    edit only within EDIT_WINDOW_SECONDS of the message's sending, and sends the chat no new notification.

    Returns:
        Response dict on success, None on error

    Raises:
        ValueError: no `message_id`, or `text` empty or blank, before anything is sent (an edit to no words would
            blank the message, and one with no id names nothing)
    """
    if not message_id or not (text or '').strip():
        raise ValueError("an edit needs the id of the message it changes and its new words")
    return call_api(instance_id, api_token, EDIT_METHOD, edit_payload(chat_id, message_id, text), timeout=timeout)


DELETE_METHOD = "deleteMessage"


def delete_payload(chat_id: str, message_id: str) -> dict:
    """The body of the gateway's deleteMessage (0.59.0): the message `message_id` in `chat_id`, deleted for everyone.
    For a host that posts through `post` itself (its own status handling); `delete_message` is the call."""
    return {"chatId": chat_id, "idMessage": message_id}


def delete_message(instance_id: str, api_token: str, chat_id: str, message_id: str,
                   timeout: int = REQUEST_TIMEOUT) -> bool:
    """Delete a message from a chat for everyone (the gateway deleteMessage, 0.59.0): one the instance sent itself,
    or, in a group the instance administers, anyone's. WhatsApp decides how long after its sending a message can
    still be deleted for everyone. The gateway answers 200 with no body (measured 11/29/26), so this reads the status
    alone and never the JSON `call_api` expects. True means the gateway took the request, not that WhatsApp removed
    the message: the instance's own journal (getChatHistory) keeps listing it.

    Returns:
        True on a 200, False on any other answer or a failed request (an ERROR line naming the method, never the URL)

    Raises:
        ValueError: no `message_id`, before anything is sent
    """
    if not message_id:
        raise ValueError("a delete needs the id of the message it removes")
    try:
        resp = post(instance_id, api_token, DELETE_METHOD, delete_payload(chat_id, message_id), timeout)
    except Exception as e:
        logger.error(f"Error calling {DELETE_METHOD}: {e}")
        return False
    if resp.status_code == 200:
        return True
    logger.error(f"{DELETE_METHOD} returned {resp.status_code}: {(resp.text or '').strip()[:300]}")
    return False
