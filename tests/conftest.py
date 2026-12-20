import email
import email.policy
import queue
from unittest.mock import MagicMock

import pytest

from multi_email_mcp import auth, config


@pytest.fixture(autouse=True)
def account(monkeypatch):
    """Every test runs as the account "test", with no cached sign-in."""
    monkeypatch.delenv("MULTI_EMAIL_MCP_READ_ONLY", raising=False)
    monkeypatch.delenv("MULTI_EMAIL_MCP_ATTACH_DIRS", raising=False)
    config.use("test")
    monkeypatch.setattr(auth, "_creds", None)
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
    A batch answers each thread id from gmail.batch and fails the ids that
    are missing from it. gmail.retries records the retries each call asked
    for, and the signed-in address is me@x.test.
    """
    client = MagicMock()
    client.queue, client.batch, client.retries = [], {}, []
    client.new_batch_http_request.side_effect = Batch

    def call(request, retries=None):
        client.retries.append(retries)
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


@pytest.fixture
def outbox(tmp_path, monkeypatch):
    """A folder the server may send files from, holding one PDF."""
    folder = tmp_path / "outbox"
    folder.mkdir()
    (folder / "rates.pdf").write_bytes(b"%PDF-1.7")
    monkeypatch.setattr(config, "ATTACH_DIRS", [str(folder)])
    return folder
