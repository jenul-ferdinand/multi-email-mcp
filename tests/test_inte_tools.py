"""Whole tools against canned Gmail API payloads, with no network.

Each test runs a tool through server, parsing and models together; only the
Gmail client is faked.
"""

import base64
from unittest.mock import MagicMock

import pytest
from mcp.server.mcpserver.exceptions import ToolError, UnexpectedToolError

from multi_email_mcp import (
    auth,
    config,
    registry,
    server,
    tools_attachments,
    tools_labels,
    tools_threads,
)


def b64(text):
    return base64.urlsafe_b64encode(text.encode()).decode()


MESSAGE = {
    "id": "m1",
    "internalDate": "1700000000000",
    "labelIds": ["INBOX", "UNREAD"],
    "snippet": "hello",
    "payload": {
        "headers": [
            {"name": "From", "value": "a@example.com"},
            {"name": "Subject", "value": "Rates notice"},
        ],
        "parts": [
            {"mimeType": "text/plain", "body": {"data": b64("hello world")}},
            {
                "mimeType": "application/pdf",
                "filename": "rates.pdf",
                "body": {"attachmentId": "att1", "size": 1234},
            },
        ],
    },
}


@pytest.fixture
def gmail(monkeypatch):
    """Replace the Gmail client; auth.call returns whatever was queued."""
    client, queue = MagicMock(), []
    monkeypatch.setattr(auth, "client", lambda: client)
    monkeypatch.setattr(auth, "call", lambda request: queue.pop(0))
    client.queue = queue
    return client


def test_get_thread_reads_body_and_attachments(gmail):
    gmail.queue.append({"id": "t1", "messages": [MESSAGE]})
    thread = tools_threads.get_thread("t1", max_chars_per_message=5)
    message = thread.messages[0]
    assert message.sender == "a@example.com"
    assert message.body == "hello" and message.truncated
    assert message.attachments[0].filename == "rates.pdf"
    assert message.attachments[0].index == 0


def test_search_threads_summarises_and_marks_failures(gmail):
    gmail.queue.append(
        {"threads": [{"id": "t1"}, {"id": "t2"}], "nextPageToken": "next"}
    )

    def batch(callback):
        callback("t1", {"messages": [MESSAGE]}, None)
        callback("t2", None, Exception("boom"))
        return MagicMock()

    gmail.new_batch_http_request.side_effect = batch
    result = tools_threads.search_threads("rates")
    ok, failed = result.threads
    assert ok.subject == "Rates notice" and ok.message_count == 1
    assert ok.label_ids == ["INBOX", "UNREAD"]
    assert failed.error == "could not load"
    assert result.next_page_token == "next"


def test_list_labels_sorted_by_name(gmail):
    gmail.queue.append(
        {
            "labels": [
                {"id": "2", "name": "Tax", "type": "user"},
                {"id": "1", "name": "Bills", "type": "user"},
            ]
        }
    )
    assert [label.name for label in tools_labels.list_labels()] == [
        "Bills",
        "Tax",
    ]


def test_download_attachment_saves_once_and_refuses_to_overwrite(
    gmail, tmp_path
):
    gmail.queue += [MESSAGE, {"data": b64("%PDF")}]
    saved = tools_attachments.download_attachment(
        "m1", index=0, save_dir=str(tmp_path)
    )
    assert saved.path == str(tmp_path / "rates.pdf") and saved.size == 4
    assert (tmp_path / "rates.pdf").read_bytes() == b"%PDF"

    gmail.queue += [MESSAGE, {"data": b64("new")}]
    with pytest.raises(ToolError, match="already exists"):
        tools_attachments.download_attachment(
            "m1", index=0, save_dir=str(tmp_path)
        )
    assert (tmp_path / "rates.pdf").read_bytes() == b"%PDF"


def test_server_is_named_after_the_account_and_has_every_tool():
    mcp = server.build()
    assert mcp.name == "gmail-test"
    assert len(registry.TOOLS) == 9


@pytest.mark.anyio
async def test_arguments_outside_limits_are_rejected():
    with pytest.raises(ToolError, match="max_results"):
        await server.build().call_tool("search_threads", {"max_results": 500})


@pytest.mark.anyio
async def test_expired_sign_in_tells_the_agent_what_to_run(monkeypatch):
    monkeypatch.setattr(config, "TOKEN", "/nonexistent/token.json")
    with pytest.raises(ToolError, match="multi-email-mcp test auth") as error:
        await server.build().call_tool("get_profile", {})
    assert not isinstance(error.value, UnexpectedToolError)
