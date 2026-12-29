"""The saved sign-in and what refreshing it asks Google for."""

import json
from datetime import datetime
from types import SimpleNamespace
from urllib.parse import parse_qs

import pytest
from google.oauth2.credentials import Credentials

from multi_email_mcp.gmail import auth
from multi_email_mcp.shared import config

MODIFY = "https://www.googleapis.com/auth/gmail.modify"


class Request:
    def execute(self, http=None, num_retries=0):
        return "sent"


@pytest.fixture
def google(monkeypatch, tmp_path):
    """Google's token server, and a folder for the sign-ins made there.

    sign_in() saves one that has to be refreshed before its first use. As at
    Google, a refresh may name only permissions that were granted, and gets
    them all when it names none.
    """
    google = SimpleNamespace(granted={})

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

    def refresh(body, **_):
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

    google.sign_in = sign_in
    monkeypatch.setattr(config, "HOME", str(tmp_path))
    monkeypatch.setattr(auth, "Request", lambda: refresh)
    return google


def test_an_older_sign_in_works_after_a_permission_is_added(
    google, monkeypatch
):
    google.sign_in("old", MODIFY)
    monkeypatch.setattr(auth, "SCOPES", [MODIFY, "added later"])
    assert auth.call(Request()) == "sent"
