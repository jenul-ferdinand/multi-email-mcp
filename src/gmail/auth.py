"""Google sign-in, the stored token, and the Gmail API client.

Failures the agent can act on are raised as ToolError: mcp 2.x only passes
that type's message on, and hides the text of any other exception.
"""

import json
import os
import queue
import sys
import tempfile
import threading
import time

import httplib2
from google.auth.exceptions import RefreshError, TransportError
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_httplib2 import AuthorizedHttp
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
from googleapiclient.http import BatchHttpRequest, build_http
from mcp.server.mcpserver.exceptions import ToolError

from multi_email_mcp.shared import config

RETRIES = 4
BATCH = 20
PAUSES = (0, 2, 4, 8, 12, 12, 12, 12)
CLIENT = os.path.join(config.HOME, "credentials.json")
SCOPES = [
    "https://www.googleapis.com/auth/gmail.modify",
    "https://www.googleapis.com/auth/gmail.settings.filters",
]

_lock = threading.Lock()
_creds = None
_loaded = ""
_service = None
_address = None
_pool = queue.LifoQueue()


def token():
    """Where the signed-in account's token is kept."""
    return os.path.join(config.HOME, "tokens", f"{config.ACCOUNT}.json")


def _stored():
    """What the token file holds, or "" if there is none."""
    try:
        with open(token()) as f:
            return f.read()
    except FileNotFoundError:
        return ""


def save(creds):
    """Swap in a new token file whole, since other servers may be reading.

    mkstemp makes it readable by its owner only.
    """
    folder = os.path.dirname(token())
    os.makedirs(folder, mode=0o700, exist_ok=True)
    fd, new = tempfile.mkstemp(dir=folder)
    with os.fdopen(fd, "w") as f:
        f.write(creds.to_json())
    os.replace(new, token())


def _credentials():
    """Load or refresh the stored sign-in. The caller holds _lock.

    Every session runs its own server on the same file. So the file is
    loaded again when it has changed, and a refresh is saved only over the
    sign-in it came from: a new one must not be lost to an old one.

    It is loaded with no permissions named, so a refresh gets what the
    account granted. Google refuses one that names anything more.
    """
    global _creds, _loaded, _service, _address, _pool
    stored = _stored()
    if _creds is None or stored != _loaded:
        if not stored:
            raise ToolError(config.REAUTH)
        _creds = Credentials.from_authorized_user_info(json.loads(stored), [])
        _loaded = stored
        _service, _address, _pool = None, None, queue.LifoQueue()
    if not _creds.valid:
        try:
            _creds.refresh(Request())
        except RefreshError as e:
            _creds = None
            raise ToolError(f"{config.REAUTH} ({e})") from e
        except TransportError as e:
            raise ToolError(f"Network error talking to Gmail: {e}") from e
        if _stored() == _loaded:
            save(_creds)
            _loaded = _creds.to_json()
    return _creds


def client():
    """The Gmail API object that tools build requests from.

    It is shared and sends nothing itself: pass each request to call().
    """
    global _service
    with _lock:
        creds = _credentials()
        if _service is None:
            _service = build(
                "gmail", "v1", credentials=creds, cache_discovery=False
            )
        return _service


def call(request, retries=RETRIES):
    """Send one request, or one batch, on a pooled connection.

    Pass retries=0 for a request that must not run twice, such as a send.
    """
    with _lock:
        creds, pool = _credentials(), _pool
    try:
        http = pool.get_nowait()
    except queue.Empty:
        http = AuthorizedHttp(creds, http=build_http())
    batch = isinstance(request, BatchHttpRequest)
    options = {} if batch else {"num_retries": retries}
    try:
        return request.execute(http=http, **options)
    except HttpError as e:
        if "insufficient_scope" in e.resp.get("www-authenticate", ""):
            raise ToolError(
                "This account was signed in before the server asked for the "
                f"permission this needs. {config.SIGN_IN}"
            ) from e
        raise ToolError(f"Gmail API error {e.status_code}: {e.reason}") from e
    except RefreshError as e:
        raise ToolError(f"{config.REAUTH} ({e})") from e
    except (OSError, httplib2.HttpLib2Error, TransportError) as e:
        raise ToolError(f"Network error talking to Gmail: {e}") from e
    finally:
        pool.put(http)


def address():
    """The signed-in email address, asked for once per sign-in."""
    global _address
    if _address is None:
        profile = call(client().users().getProfile(userId="me"))
        _address = profile["emailAddress"]
    return _address


def view_url(thread_id):
    """A link that opens a thread in Gmail, in this account, or "".

    Gmail addresses a thread as thread-f: followed by its id as a decimal
    number. This never raises: a tool that has already sent or changed
    something must not report failure because the link could not be built.
    """
    if not thread_id:
        return ""
    try:
        account, number = address(), int(thread_id, 16)
    except (ToolError, ValueError):
        return ""
    base = "https://mail.google.com/mail/"
    return f"{base}?authuser={account}#all/thread-f:{number}"


def signature():
    """The HTML signature of the account's primary address, or ""."""
    listing = call(client().users().settings().sendAs().list(userId="me"))
    for sender in listing.get("sendAs", []):
        if sender.get("isPrimary"):
            return sender.get("signature", "")
    return ""


def call_many(gmail, requests):
    """Send several requests in batches and return the answers by key.

    requests maps a key to a function that builds that request. Google runs
    a batch all at once and refuses part of a batch of 50, so one holds no
    more than BATCH. The refused ones are sent again together after a pause.
    The pauses add up to a minute, because a used-up quota is refused for
    that long. A request that fails in another way, or every time, is left
    out of the result.
    """
    found, refused, left = {}, [], list(requests)

    def collect(key, answer, error):
        if error is None:
            found[key] = answer
        elif error.status_code in (403, 429) or error.status_code >= 500:
            refused.append(key)

    for pause in PAUSES:
        if not left:
            break
        time.sleep(pause)
        for start in range(0, len(left), BATCH):
            batch = gmail.new_batch_http_request(callback=collect)
            for key in left[start : start + BATCH]:
                batch.add(requests[key](), request_id=key)
            call(batch)
        left, refused = refused, []
    return found


def sign_in():
    from google_auth_oauthlib.flow import InstalledAppFlow

    if not os.path.isfile(CLIENT):
        sys.exit(f"missing {CLIENT}")
    flow = InstalledAppFlow.from_client_secrets_file(CLIENT, SCOPES)
    try:
        creds = flow.run_local_server(
            host="localhost",
            port=0,
            open_browser=False,
            authorization_prompt_message=(
                "Open this URL in your browser and tick every box Google "
                "shows:\n{url}\n"
            ),
            success_message=(
                "You can close this tab. The terminal says whether you are "
                "signed in."
            ),
            timeout_seconds=600,
            access_type="offline",
            prompt="consent",
        )
    except Warning as e:
        sys.exit(
            f"Not signed in: a box was left unticked. Run this again. ({e})"
        )
    save(creds)
    profile = (
        build("gmail", "v1", credentials=creds, cache_discovery=False)
        .users()
        .getProfile(userId="me")
        .execute()
    )
    print("signed in as", profile["emailAddress"])
