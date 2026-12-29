"""The saved sign-in: refreshing it, sharing it between servers, renewing it."""

import json
import os
import stat
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import MagicMock
from urllib.parse import parse_qs

import pytest
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from mcp.server.mcpserver.exceptions import ToolError
from requests_oauthlib import OAuth2Session

from multi_email_mcp.gmail import auth
from multi_email_mcp.shared import config

MODIFY = "https://www.googleapis.com/auth/gmail.modify"


class Request:
    """Records the connection auth.call sent it on."""

    def execute(self, http, num_retries=0):
        self.http = http
        return "sent"


@pytest.fixture
def google(monkeypatch, tmp_path):
    """Google's token server, and a folder for the sign-ins made there.

    sign_in() saves one that has to be refreshed before its first use. As at
    Google, a refresh may name only permissions that were granted, and gets
    them all when it names none. meanwhile() runs during the next refresh.
    """
    google = SimpleNamespace(granted={}, meanwhile=None)

    def sign_in(name, *permissions):
        google.granted[name] = permissions
        auth.save(
            Credentials(
                "spent",
                refresh_token=name,
                client_id="id",
                client_secret="secret",
                scopes=list(permissions),
                expiry=datetime(2020, 1, 1),
            )
        )

    def saved():
        with open(auth.token()) as f:
            return json.load(f)

    def refresh(body, **_):
        during, google.meanwhile = google.meanwhile, None
        if during:
            during()
        form = parse_qs(body.decode())
        name = form["refresh_token"][0]
        granted = google.granted[name]
        if not set(form.get("scope", [""])[0].split()) <= set(granted):
            return SimpleNamespace(
                status=400, data=b'{"error":"invalid_scope"}'
            )
        answer = {
            "access_token": f"fresh {name}",
            "expires_in": 3600,
            "scope": " ".join(granted),
        }
        return SimpleNamespace(status=200, data=json.dumps(answer).encode())

    google.sign_in, google.saved = sign_in, saved
    monkeypatch.setattr(config, "HOME", str(tmp_path))
    monkeypatch.setattr(auth, "Request", lambda: refresh)
    return google


def test_an_older_sign_in_works_after_a_permission_is_added(
    google, monkeypatch
):
    google.sign_in("old", MODIFY)
    monkeypatch.setattr(auth, "SCOPES", [MODIFY, "added later"])
    assert auth.call(Request()) == "sent"


def test_a_running_server_moves_to_a_new_sign_in(google):
    first, second = Request(), Request()
    google.sign_in("old", MODIFY)
    auth.call(first)
    google.sign_in("new", *auth.SCOPES)
    auth.call(second)
    assert second.http.credentials.refresh_token == "new"
    assert second.http is not first.http and auth._pool.qsize() == 1
    assert google.saved()["refresh_token"] == "new"


def test_a_refresh_leaves_a_sign_in_made_meanwhile_alone(google):
    google.sign_in("old", MODIFY)
    google.meanwhile = lambda: google.sign_in("new", *auth.SCOPES)
    auth.call(Request())
    assert google.saved()["refresh_token"] == "new"
    later = Request()
    auth.call(later)
    assert later.http.credentials.token == "fresh new"


def test_a_running_server_stops_when_its_sign_in_is_deleted(google):
    google.sign_in("old", MODIFY)
    auth.call(Request())
    os.remove(auth.token())
    with pytest.raises(ToolError, match="multi-email-mcp test auth"):
        auth.call(Request())
    assert not os.path.exists(auth.token())


def test_a_refresh_is_saved_for_the_owner_only(google):
    first, second = Request(), Request()
    google.sign_in("old", MODIFY)
    auth.call(first)
    auth.call(second)
    assert second.http is first.http
    assert google.saved()["token"] == "fresh old"
    assert stat.S_IMODE(os.stat(auth.token()).st_mode) == 0o600
    assert os.listdir(os.path.dirname(auth.token())) == ["test.json"]


def test_a_save_that_fails_leaves_the_sign_in_there_was(google):
    google.sign_in("old", MODIFY)
    with pytest.raises(AttributeError):
        auth.save(None)
    assert google.saved()["refresh_token"] == "old"


def test_a_box_left_unticked_keeps_the_sign_in_there_was(
    google, monkeypatch, tmp_path
):
    client = {"client_id": "id", "client_secret": "secret"}
    client |= {"auth_uri": "https://x.test/", "token_uri": "https://x.test/"}
    (tmp_path / "client").write_text(json.dumps({"installed": client}))
    answer = MagicMock(status_code=200)
    answer.text = json.dumps({"access_token": "new", "scope": MODIFY})
    monkeypatch.setattr(auth, "CLIENT", str(tmp_path / "client"))
    monkeypatch.setattr(OAuth2Session, "request", lambda *_, **__: answer)
    monkeypatch.setattr(
        InstalledAppFlow,
        "run_local_server",
        lambda flow, **_: flow.fetch_token(code="approved"),
    )
    google.sign_in("old", MODIFY)
    with pytest.raises(SystemExit, match="a box was left unticked"):
        auth.sign_in()
    assert google.saved()["refresh_token"] == "old"
