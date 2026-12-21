"""The Thunderbird tools on canned add-on answers, with no Thunderbird."""

import base64

import pytest
from mcp.server.mcpserver.exceptions import ToolError

from multi_email_mcp import thunderbird, tools_thunderbird

HEADER = {
    "id": "<a1@x.test> /INBOX",
    "folder": "/INBOX",
    "subject": "Rates notice",
    "sender": "Council <rates@x.test>",
    "to": "me@x.test",
    "cc": "",
    "date": 1700000000000,
    "read": True,
    "flagged": False,
    "size": 2048,
}
PART = {
    "part": "1.2",
    "filename": "../../rates.pdf",
    "mime_type": "application/pdf",
    "size": 3,
}


@pytest.fixture
def addon(monkeypatch):
    """Replace the link: calls are recorded and answered from a queue."""
    calls, answers = [], []

    def call(command, **args):
        calls.append((command, args))
        return answers.pop(0)

    monkeypatch.setattr(thunderbird, "call", call)
    call.calls, call.answers = calls, answers
    return call


def test_search_passes_fields_on_and_pages(addon):
    addon.answers.append({"total": 3, "capped": False, "messages": [HEADER]})
    found = tools_thunderbird.search_messages(
        folder="/INBOX", sender="rates", since="2026-01-31", max_results=1
    )
    command, args = addon.calls[0]
    assert command == "search" and args["author"] == "rates"
    assert args["folder"] == "/INBOX" and args["before"] is None
    assert isinstance(args["since"], int) and args["unread"] is None
    assert found.total == 3 and found.next_offset == 1
    assert found.messages[0].date.startswith("2023-11-1")


def test_search_rejects_a_date_it_cannot_read(addon):
    with pytest.raises(ToolError, match="since must look like"):
        tools_thunderbird.search_messages(since="last week")
    assert addon.calls == []


def test_get_message_falls_back_to_html_and_cuts_long_bodies(addon):
    html = "<p>Pay by <a href='https://x.test/pay'>Friday</a></p>"
    addon.answers.append({**HEADER, "plain": " ", "html": html})
    message = tools_thunderbird.get_message(HEADER["id"])
    assert message.body == "Pay by Friday ( https://x.test/pay )"
    assert message.html_body == "" and not message.truncated

    addon.answers.append({**HEADER, "plain": "x" * 50, "attachments": [PART]})
    message = tools_thunderbird.get_message(HEADER["id"], 10)
    assert message.body == "x" * 10 and message.truncated
    assert message.attachments[0].index == 0


def test_get_message_raw_returns_the_source_as_text(addon):
    source = "Subject: caf\u00e9\r\n\r\nhi".encode().decode("latin-1")
    addon.answers.append({**HEADER, "raw": source})
    message = tools_thunderbird.get_message(HEADER["id"], format="raw")
    assert message.raw == "Subject: caf\u00e9\r\n\r\nhi" and message.body == ""


def test_download_keeps_a_hostile_filename_inside_the_folder(addon, outbox):
    data = {"data": base64.b64encode(b"pdf").decode()}
    addon.answers += [{**HEADER, "attachments": [PART]}, data]
    saved = tools_thunderbird.download_attachment(
        HEADER["id"], index=0, save_dir=str(outbox / "saved")
    )
    assert saved.path == str(outbox / "saved" / "rates.pdf")
    assert addon.calls[1] == ("attachment", {"id": HEADER["id"], "part": "1.2"})

    addon.answers += [{**HEADER, "attachments": [PART]}, data]
    with pytest.raises(ToolError, match="outside the folders"):
        tools_thunderbird.download_attachment(
            HEADER["id"], index=0, save_dir="/etc"
        )


def test_download_names_the_choices_when_none_matches(addon):
    addon.answers.append({**HEADER, "attachments": [PART]})
    with pytest.raises(ToolError, match="0: ../../rates.pdf"):
        tools_thunderbird.download_attachment(HEADER["id"], filename="x.pdf")


def test_list_folders_and_profile_shape_the_answers(addon):
    inbox = {"path": "/INBOX", "name": "Inbox", "roles": ["inbox"]}
    addon.answers += [
        [{**inbox, "total": 9, "unread": 2}],
        {"address": "me@x.test", "folders": 1},
    ]
    folder = tools_thunderbird.list_folders()[0]
    assert (folder.role, folder.total, folder.unread) == ("inbox", 9, 2)
    assert tools_thunderbird.get_profile().email_address == "me@x.test"
