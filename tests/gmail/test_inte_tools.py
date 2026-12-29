"""Whole tools against canned Gmail API payloads, with no network.

Each test runs a tool through server, parsing and models together; only the
Gmail client is faked.
"""

import base64
from pathlib import Path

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
    gmail.batch["t1"] = {"messages": [MESSAGE, {**MESSAGE, "id": "m2"}]}
    result = tools_threads.search_threads("rates")
    ok, failed = result.threads
    assert ok.subject == "Rates notice" and ok.message_count == 2
    assert ok.message_ids == ["m1", "m2"]
    assert ok.label_ids == ["INBOX", "UNREAD"]
    assert failed.error == "could not load"
    assert result.next_page_token == "next"
    assert gmail.queue == []


def test_get_threads_batches_and_keeps_order(gmail):
    gmail.batch["t2"] = {"id": "t2", "messages": [MESSAGE, MESSAGE]}
    gmail.batch["t1"] = {"id": "t1", "messages": [MESSAGE]}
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


def with_files(message_id, *names):
    """A message with attachments of these names and ids like m1-0."""
    parts = [
        {"filename": name, "body": {"attachmentId": f"{message_id}-{i}"}}
        for i, name in enumerate(names)
    ]
    return {"id": message_id, "payload": {"parts": parts}}


def test_download_attachments_keeps_every_file_of_one_name(gmail, outbox):
    gmail.batch |= {
        "m1": with_files("m1", "bill.pdf", "bill.pdf"),
        "m1/0": {"data": b64("one")},
        "m1/1": {"data": b64("two")},
        "m2": with_files("m2", "bill.pdf"),
        "m2/0": {"data": b64("three")},
        "m3": with_files("m3"),
    }
    found = tools_attachments.download_attachments(
        ["m2", "m1", "m2", "m3"], save_dir=str(outbox)
    )
    assert [m.id for m in found] == ["m2", "m1", "m3"]
    assert [m.error for m in found] == [None] * 3
    assert {
        f.path: Path(f.path).read_text() for m in found for f in m.files
    } == {
        str(outbox / "m2" / "00 bill.pdf"): "three",
        str(outbox / "m1" / "00 bill.pdf"): "one",
        str(outbox / "m1" / "01 bill.pdf"): "two",
    }
    asked = gmail.users().messages().attachments().get.call_args_list
    assert [(c.kwargs["messageId"], c.kwargs["id"]) for c in asked] == [
        ("m2", "m2-0"),
        ("m1", "m1-0"),
        ("m1", "m1-1"),
    ]


def test_download_attachments_names_what_it_did_not_save(gmail, outbox):
    gmail.batch |= {
        "m1": with_files("m1", "a.pdf", "b.pdf", "c.pdf"),
        "m1/0": {"data": b64("a")},
        "m1/2": {"data": b64("c")},
    }
    edited = outbox / "m1" / "02 c.pdf"
    edited.parent.mkdir()
    edited.write_text("mine")
    asked = ["m1", "gone"]
    partly, gone = tools_attachments.download_attachments(asked, str(outbox))
    assert [Path(f.path).name for f in partly.files] == ["00 a.pdf"]
    assert partly.error and "01 b.pdf: could not load; 02 c.pdf" in partly.error
    assert "already exists" in partly.error and edited.read_text() == "mine"
    assert (gone.files, gone.error) == ([], "could not load")

    gmail.batch["m1/1"] = {"data": b64("b")}
    (whole,) = tools_attachments.download_attachments(
        ["m1"], str(outbox), overwrite=True
    )
    assert whole.error is None and len(whole.files) == 3
    assert edited.read_text() == "c"


def test_download_attachments_checks_the_folder_before_reading_mail(
    gmail, outbox, tmp_path
):
    with pytest.raises(ToolError, match="outside the folders"):
        tools_attachments.download_attachments(["m1"], str(tmp_path))
    gmail.new_batch_http_request.assert_not_called()


def test_server_is_named_after_the_account_and_has_every_tool():
    mcp = server.build()
    assert mcp.name == "gmail-test"
    assert len(registry.tools("gmail")) == 38


@pytest.mark.anyio
async def test_arguments_outside_limits_are_rejected():
    with pytest.raises(ToolError, match="max_results"):
        await server.build().call_tool("search_threads", {"max_results": 500})


@pytest.mark.anyio
async def test_expired_sign_in_tells_the_agent_what_to_run(monkeypatch):
    monkeypatch.setattr(config, "HOME", "/nonexistent")
    with pytest.raises(ToolError, match="multi-email-mcp test auth") as error:
        await server.build().call_tool("get_profile", {})
    assert not isinstance(error.value, UnexpectedToolError)


@pytest.mark.anyio
async def test_read_only_build_registers_only_the_reading_tools(monkeypatch):
    monkeypatch.setattr(config, "READ_ONLY", True)
    tools = await server.build().list_tools()
    assert len(tools) == 14
    hints = [tool.annotations for tool in tools]
    assert all(hint and hint.read_only_hint for hint in hints)
    with pytest.raises(ToolError, match="Unknown tool"):
        await server.build().call_tool("send_message", {"to": "a@x.test"})
