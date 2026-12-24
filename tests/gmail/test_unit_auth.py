"""auth.call and call_many: connections, retries and error reporting."""

from itertools import repeat
from types import SimpleNamespace
from unittest.mock import MagicMock

import httplib2
import pytest
from google.auth.exceptions import RefreshError, TransportError
from googleapiclient.errors import HttpError
from googleapiclient.http import BatchHttpRequest
from mcp.server.mcpserver.exceptions import ToolError

from multi_email_mcp.gmail import auth


class Request:
    """Records how auth.call executed it."""

    def __init__(self, during=None, error=None):
        self.during, self.error = during, error

    def execute(self, http=None, num_retries=0):
        self.http, self.num_retries = http, num_retries
        if self.during:
            self.during()
        if self.error:
            raise self.error
        return "sent"


class Batch(BatchHttpRequest):
    def execute(self, http=None):
        self.http = http


@pytest.fixture(autouse=True)
def signed_in(monkeypatch):
    monkeypatch.setattr(auth, "_creds", MagicMock(valid=True))


def test_calls_one_after_another_reuse_the_connection():
    first, second = Request(), Request()
    assert auth.call(first) == "sent"
    auth.call(second)
    assert first.http is second.http
    assert auth._pool.qsize() == 1


def test_overlapping_calls_get_a_connection_each():
    inner = Request()
    outer = Request(during=lambda: auth.call(inner))
    auth.call(outer)
    assert outer.http is not inner.http
    assert auth._pool.qsize() == 2


def test_requests_are_retried_and_batches_are_not():
    request = Request()
    auth.call(request)
    assert request.num_retries == auth.RETRIES > 0
    batch = Batch(batch_uri="https://example.test/batch")
    auth.call(batch)
    assert batch.http is request.http


def test_http_error_reaches_the_agent_and_frees_the_connection():
    response = httplib2.Response({"status": "429"})
    request = Request(error=HttpError(response, b"{}"))
    with pytest.raises(ToolError, match="Gmail API error 429"):
        auth.call(request)
    assert auth._pool.qsize() == 1


def test_sign_in_rejected_mid_request_tells_the_agent_what_to_run():
    request = Request(error=RefreshError("invalid_grant"))
    with pytest.raises(ToolError, match="multi-email-mcp test auth"):
        auth.call(request)


def test_new_sign_in_drops_connections_from_the_old_one(monkeypatch):
    auth.call(Request())
    old_pool = auth._pool
    monkeypatch.setattr(auth, "_creds", None)
    monkeypatch.setattr(auth.os.path, "isfile", lambda path: True)
    loader = MagicMock(return_value=MagicMock(valid=True))
    monkeypatch.setattr(auth.Credentials, "from_authorized_user_file", loader)
    auth.call(Request())
    assert auth._pool is not old_pool and auth._pool.qsize() == 1


def test_sends_can_turn_retries_off():
    request = Request()
    auth.call(request, retries=0)
    assert request.num_retries == 0


def test_address_is_asked_for_once_and_used_in_gmail_links(monkeypatch):
    calls = []

    def call(request):
        calls.append(request)
        return {"emailAddress": "me@x.test"}

    monkeypatch.setattr(auth, "client", MagicMock)
    monkeypatch.setattr(auth, "call", call)
    link = "https://mail.google.com/mail/?authuser=me@x.test#all/thread-f:255"
    assert auth.view_url("ff") == link
    assert auth.address() == "me@x.test" and len(calls) == 1
    assert auth.view_url("") == ""


def test_gmail_link_is_empty_for_an_id_that_is_not_hex(monkeypatch):
    monkeypatch.setattr(auth, "address", lambda: "me@x.test")
    assert auth.view_url("not-hex") == ""


def test_signature_is_the_primary_address_one(monkeypatch):
    listing = {
        "sendAs": [
            {"sendAsEmail": "alias@x.test", "signature": "<i>alias</i>"},
            {"isPrimary": True, "signature": "<b>Ann</b>"},
        ]
    }
    monkeypatch.setattr(auth, "client", MagicMock)
    monkeypatch.setattr(auth, "call", lambda request: listing)
    assert auth.signature() == "<b>Ann</b>"
    listing["sendAs"].pop()
    assert auth.signature() == ""


def test_gmail_link_is_empty_when_the_address_cannot_be_fetched(monkeypatch):
    def fail(request):
        raise ToolError("Gmail API error 429")

    monkeypatch.setattr(auth, "client", MagicMock)
    monkeypatch.setattr(auth, "call", fail)
    assert auth.view_url("ff") == ""


@pytest.mark.parametrize("error", [TimeoutError, TransportError])
def test_network_failure_reaches_the_agent_with_a_reason(error):
    request = Request(error=error("timed out"))
    with pytest.raises(ToolError, match="Network error talking to Gmail"):
        auth.call(request)
    assert auth._pool.qsize() == 1


def test_network_failure_during_refresh_keeps_the_sign_in(monkeypatch):
    creds = MagicMock(valid=False)
    creds.refresh.side_effect = [TransportError("unreachable"), None]
    save = MagicMock()
    monkeypatch.setattr(auth, "_creds", creds)
    monkeypatch.setattr(auth, "save", save)
    with pytest.raises(ToolError, match="Gmail: unreachable"):
        auth.call(Request())
    save.assert_not_called()
    assert auth.call(Request()) == "sent"
    save.assert_called_once_with(creds)


@pytest.fixture
def google(monkeypatch):
    """A Gmail client whose batches answer a key with its next status.

    A key with no status left gets its answer. google.sent holds the keys of
    each batch, and google.pauses the seconds waited between them.
    """
    client = SimpleNamespace(statuses={}, sent=[], pauses=[])

    class Batch:
        def __init__(self, callback):
            self.callback, self.keys = callback, []

        def add(self, request, request_id):
            self.keys.append(request_id)

    def call(batch):
        client.sent.append(batch.keys)
        for key in batch.keys:
            status = next(client.statuses.get(key, iter(())), None)
            error = status and HttpError(
                httplib2.Response({"status": status}), b"{}"
            )
            batch.callback(key, None if error else f"answer {key}", error)

    client.new_batch_http_request = Batch
    monkeypatch.setattr(auth, "call", call)
    monkeypatch.setattr(auth.time, "sleep", client.pauses.append)
    return client


def test_many_requests_go_out_twenty_at_a_time(google):
    keys = [str(n) for n in range(45)]
    found = auth.call_many(google, dict.fromkeys(keys, str))
    assert found == {key: f"answer {key}" for key in keys}
    assert [len(batch) for batch in google.sent] == [20, 20, 5]


def test_refused_requests_are_sent_again_together(google):
    google.statuses = {"b": iter([429]), "c": iter([403, 503])}
    found = auth.call_many(google, dict.fromkeys("abcd", str))
    assert google.sent == [["a", "b", "c", "d"], ["b", "c"], ["c"]]
    assert google.pauses == [0, 2, 4]
    assert set(found) == set("abcd")


def test_a_request_that_cannot_work_is_not_sent_again(google):
    google.statuses = {"b": iter([404])}
    assert set(auth.call_many(google, dict.fromkeys("ab", str))) == {"a"}
    assert google.sent == [["a", "b"]]


def test_a_used_up_quota_is_waited_out_for_a_minute(google):
    google.statuses = {"b": repeat(403)}
    assert set(auth.call_many(google, dict.fromkeys("ab", str))) == {"a"}
    assert sum(google.pauses) >= 60
