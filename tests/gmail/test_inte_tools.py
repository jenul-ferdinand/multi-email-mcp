"""Whole tools against canned Gmail API payloads, with no network.

Each test runs a tool through server, parsing and models together; only the
Gmail client is faked.
"""

import base64

import pytest
from mcp.server.mcpserver.exceptions import ToolError, UnexpectedToolError

from multi_email_mcp import server
from multi_email_mcp.gmail import tools_attachments, tools_labels, tools_threads
from multi_email_mcp.shared import config, registry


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
    gmail.batch["t1"] = {"messages": [MESSAGE]}
    gmail.queue.append(ToolError("Gmail API error 404"))
    result = tools_threads.search_threads("rates")
    ok, failed = result.threads
    assert ok.subject == "Rates notice" and ok.message_count == 1
    assert ok.label_ids == ["INBOX", "UNREAD"]
    assert failed.error == "could not load"
    assert result.next_page_token == "next"
    assert gmail.queue == []


def test_get_threads_batches_retries_and_keeps_order(gmail):
    gmail.batch["t1"] = {"id": "t1", "messages": [MESSAGE]}
    gmail.queue += [
        {"id": "t2", "messages": [MESSAGE, MESSAGE]},
        ToolError("Gmail API error 404"),
    ]
    threads = tools_threads.get_threads(["t1", "t2", "t1", "t3"])
    assert [t.id for t in threads] == ["t1", "t2", "t3"]
    assert [len(t.messages) for t in threads] == [1, 2, 0]
    assert threads[0].messages[0].body == "hello world"
    assert threads[0].error is None
    assert threads[2].error == "could not load"
    assert gmail.new_batch_http_request.call_count == 1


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


def test_download_attachment_saves_once_and_refuses_to_overwrite(gmail, outbox):
    folder = outbox / "saved"
    gmail.queue += [MESSAGE, {"data": b64("new")}]
    saved = tools_attachments.download_attachment(
        "m1", index=0, save_dir=str(folder)
    )
    assert saved.path == str(folder / "rates.pdf") and saved.size == 3
    assert (folder / "rates.pdf").read_bytes() == b"new"

    gmail.queue += [MESSAGE, {"data": b64("newer")}]
    with pytest.raises(ToolError, match="already exists"):
        tools_attachments.download_attachment(
            "m1", index=0, save_dir=str(folder)
        )
    assert (folder / "rates.pdf").read_bytes() == b"new"


def test_download_attachment_refuses_to_save_outside_allowed_folders(
    gmail, outbox, tmp_path
):
    ssh = tmp_path / "ssh"
    ssh.mkdir()
    (outbox / "escape").symlink_to(ssh)
    for target in (ssh, outbox / "escape", outbox / ".." / "ssh"):
        gmail.queue += [MESSAGE, {"data": b64("key")}]
        with pytest.raises(ToolError, match="outside the folders"):
            tools_attachments.download_attachment(
                "m1", index=0, save_dir=str(target), overwrite=True
            )
        gmail.queue.clear()
    assert list(ssh.iterdir()) == []


def test_server_is_named_after_the_account_and_has_every_tool():
    mcp = server.build()
    assert mcp.name == "gmail-test"
    assert len(registry.tools("gmail")) == 28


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


@pytest.mark.anyio
async def test_read_only_build_registers_only_the_reading_tools(monkeypatch):
    monkeypatch.setattr(config, "READ_ONLY", True)
    tools = await server.build().list_tools()
    assert len(tools) == 9
    hints = [tool.annotations for tool in tools]
    assert all(hint and hint.read_only_hint for hint in hints)
    with pytest.raises(ToolError, match="Unknown tool"):
        await server.build().call_tool("send_message", {"to": "a@x.test"})
