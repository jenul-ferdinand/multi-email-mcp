"""Google sign-in, the stored token, and the Gmail API client.

Failures the agent can act on are raised as ToolError: mcp 2.x only passes
that type's message on, and hides the text of any other exception.
"""

import os
import sys
import threading

from google.auth.exceptions import RefreshError
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
from mcp.server.mcpserver.exceptions import ToolError

from multi_email_mcp import config

_lock = threading.Lock()
_creds = None


def save(creds):
    os.makedirs(os.path.dirname(config.TOKEN), mode=0o700, exist_ok=True)
    fd = os.open(config.TOKEN, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(creds.to_json())


def client():
    global _creds
    with _lock:
        if _creds is None:
            if not os.path.isfile(config.TOKEN):
                raise ToolError(config.REAUTH)
            _creds = Credentials.from_authorized_user_file(
                config.TOKEN, config.SCOPES
            )
        if not _creds.valid:
            try:
                _creds.refresh(Request())
            except RefreshError as e:
                _creds = None
                raise ToolError(f"{config.REAUTH} ({e})") from e
            save(_creds)
        return build("gmail", "v1", credentials=_creds, cache_discovery=False)


def call(request):
    try:
        return request.execute()
    except HttpError as e:
        raise ToolError(f"Gmail API error {e.status_code}: {e.reason}") from e


def sign_in():
    from google_auth_oauthlib.flow import InstalledAppFlow

    if not os.path.isfile(config.CLIENT):
        sys.exit(f"missing {config.CLIENT}")
    flow = InstalledAppFlow.from_client_secrets_file(
        config.CLIENT, config.SCOPES
    )
    creds = flow.run_local_server(
        host="localhost",
        port=0,
        open_browser=False,
        authorization_prompt_message="Open this URL in your browser:\n{url}\n",
        success_message="Signed in. You can close this tab.",
        timeout_seconds=600,
        access_type="offline",
        prompt="consent",
    )
    save(creds)
    profile = (
        build("gmail", "v1", credentials=creds, cache_discovery=False)
        .users()
        .getProfile(userId="me")
        .execute()
    )
    print("signed in as", profile["emailAddress"])
