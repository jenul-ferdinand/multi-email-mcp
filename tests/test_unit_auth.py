"""auth.call: pooled connections, retries and error reporting."""

from unittest.mock import MagicMock

import httplib2
import pytest
from google.auth.exceptions import RefreshError
from googleapiclient.errors import HttpError
from googleapiclient.http import BatchHttpRequest
from mcp.server.mcpserver.exceptions import ToolError

from multi_email_mcp import auth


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
