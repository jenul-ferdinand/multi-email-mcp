import base64
import email
import email.policy
import queue
from unittest.mock import MagicMock

import pytest

from multi_email_mcp import auth, config


@pytest.fixture(autouse=True)
def account(monkeypatch):
    """Every test runs as the account "test", with no cached sign-in."""
    config.use("test")
    monkeypatch.setattr(auth, "_creds", None)
    monkeypatch.setattr(auth, "_service", None)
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
    A batch answers each thread id from gmail.batch and fails the ids that
    are missing from it.
    """
    client = MagicMock()
    client.queue, client.batch = [], {}
    client.new_batch_http_request.side_effect = Batch

    def call(request):
        if isinstance(request, Batch):
            for tid in request.ids:
                hit = client.batch.get(tid)
                error = None if hit else Exception("failed in batch")
                request.callback(tid, hit, error)
            return None
        answer = client.queue.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer

    monkeypatch.setattr(auth, "client", lambda: client)
    monkeypatch.setattr(auth, "call", call)
    return client


@pytest.fixture
def sent():
    """Parse the raw message a tool handed to a Gmail send or draft call."""

    def parse(call_args):
        body = call_args.kwargs["body"]
        raw = body.get("message", body)["raw"]
        return email.message_from_bytes(
            base64.urlsafe_b64decode(raw), policy=email.policy.default
        )

    return parse
