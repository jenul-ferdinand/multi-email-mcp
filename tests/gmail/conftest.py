import email
import email.policy
import queue
from unittest.mock import MagicMock

import httplib2
import pytest
from googleapiclient.errors import HttpError

from multi_email_mcp.gmail import auth


@pytest.fixture(autouse=True)
def signed_out(monkeypatch):
    """Every Gmail test starts with no cached sign-in."""
    monkeypatch.setattr(auth, "_creds", None)
    monkeypatch.setattr(auth, "_loaded", "")
    monkeypatch.setattr(auth, "_service", None)
    monkeypatch.setattr(auth, "_address", None)
    monkeypatch.setattr(auth, "_pool", queue.LifoQueue())


class Batch:
    """Stands in for a Gmail batch request: it only remembers its ids."""

    def __init__(self, callback):
        self.callback, self.ids = callback, []

    def add(self, request, request_id):
        self.ids.append(request_id)


@pytest.fixture
def gmail(monkeypatch):
    """Replace the Gmail client.

    auth.call returns whatever was queued, raising it if it is an exception.
    A batch answers each thread id from gmail.batch and says 404 to the ids
    that are missing from it. gmail.retries records the retries each call
    asked for, and the signed-in address is me@x.test.
    """
    client = MagicMock()
    client.queue, client.batch, client.retries = [], {}, []
    client.new_batch_http_request.side_effect = Batch
    missing = HttpError(httplib2.Response({"status": 404}), b"{}")

    def call(request, retries=None):
        client.retries.append(retries)
        if isinstance(request, Batch):
            for tid in request.ids:
                hit = client.batch.get(tid)
                request.callback(tid, hit, None if hit else missing)
            return None
        answer = client.queue.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer

    monkeypatch.setattr(auth, "client", lambda: client)
    monkeypatch.setattr(auth, "call", call)
    monkeypatch.setattr(auth, "address", lambda: "me@x.test")
    return client


@pytest.fixture
def sent():
    """Parse the raw message a tool handed to a Gmail send or draft call."""

    def parse(call_args):
        media = call_args.kwargs["media_body"]
        return email.message_from_bytes(
            media.getbytes(0, media.size()), policy=email.policy.default
        )

    return parse
