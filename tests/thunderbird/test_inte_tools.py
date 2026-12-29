"""The Thunderbird tools on canned add-on answers, with no Thunderbird."""

import base64
import inspect
from pathlib import Path

import pytest
from mcp.server.mcpserver.exceptions import ToolError

from multi_email_mcp import server
from multi_email_mcp.shared import config, registry
from multi_email_mcp.thunderbird import (
    link,
    tools_account,
    tools_attachments,
    tools_folders,
    tools_messages,
)
from multi_email_mcp.thunderbird.models import Filter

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
    calls, answers, waits = [], [], []

    def call(command, wait=None, **args):
        calls.append((command, args))
        waits.append(wait)
        answer = answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer

    monkeypatch.setattr(link, "call", call)
    call.calls, call.answers, call.waits = calls, answers, waits
    return call


def test_search_passes_fields_on_and_pages(addon):
    addon.answers.append({"total": 3, "capped": False, "messages": [HEADER]})
    found = tools_messages.search_messages(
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
        tools_messages.search_messages(since="last week")
    assert addon.calls == []


def test_get_message_falls_back_to_html_and_cuts_long_bodies(addon):
    html = "<p>Pay by <a href='https://x.test/pay'>Friday</a></p>"
    addon.answers.append({**HEADER, "plain": " ", "html": html})
    message = tools_messages.get_message(HEADER["id"])
    assert message.body == "Pay by Friday ( https://x.test/pay )"
    assert message.html_body == "" and not message.truncated

    addon.answers.append({**HEADER, "plain": "x" * 50, "attachments": [PART]})
    message = tools_messages.get_message(HEADER["id"], 10)
    assert message.body == "x" * 10 and message.truncated
    assert message.attachments[0].index == 0


def test_get_message_raw_returns_the_source_as_text(addon):
    source = "Subject: caf\u00e9\r\n\r\nhi".encode().decode("latin-1")
    addon.answers.append({**HEADER, "raw": source})
    message = tools_messages.get_message(HEADER["id"], format="raw")
    assert message.raw == "Subject: caf\u00e9\r\n\r\nhi" and message.body == ""


def test_download_keeps_a_hostile_filename_inside_the_folder(addon, outbox):
    data = {"data": base64.b64encode(b"pdf").decode()}
    addon.answers += [{**HEADER, "attachments": [PART]}, data]
    saved = tools_attachments.download_attachment(
        HEADER["id"], index=0, save_dir=str(outbox / "saved")
    )
    assert saved.path == str(outbox / "saved" / "rates.pdf")
    assert addon.calls[1] == ("attachment", {"id": HEADER["id"], "part": "1.2"})

    addon.answers += [{**HEADER, "attachments": [PART]}, data]
    with pytest.raises(ToolError, match="outside the folders"):
        tools_attachments.download_attachment(
            HEADER["id"], index=0, save_dir="/etc"
        )


def test_download_names_the_choices_when_none_matches(addon):
    addon.answers.append({**HEADER, "attachments": [PART]})
    with pytest.raises(ToolError, match="0: ../../rates.pdf"):
        tools_attachments.download_attachment(HEADER["id"], filename="x.pdf")


def content(raw):
    return {"data": base64.b64encode(raw).decode()}


def test_download_attachments_gives_each_message_its_own_folder(addon, outbox):
    addon.answers += [
        {**HEADER, "attachments": [PART, PART]},
        content(b"one"),
        content(b"two"),
        {**HEADER, "attachments": [PART]},
        content(b"three"),
    ]
    ids = [HEADER["id"], "<a1@x.test> /Bills", HEADER["id"]]
    found = tools_attachments.download_attachments(ids, str(outbox))
    assert [(m.id, m.error) for m in found] == [(ids[0], None), (ids[1], None)]
    a, b, c = (Path(f.path) for m in found for f in m.files)
    assert [p.name for p in (a, b, c)] == [
        "00 rates.pdf",
        "01 rates.pdf",
        "00 rates.pdf",
    ]
    assert [p.read_bytes() for p in (a, b, c)] == [b"one", b"two", b"three"]
    assert a.parent == b.parent != c.parent
    assert a.parent.parent == c.parent.parent == outbox


def test_download_attachments_goes_on_after_a_file_it_cannot_get(addon, outbox):
    addon.answers += [
        {**HEADER, "attachments": [PART, PART]},
        ToolError(link.UNFINISHED),
        content(b"two"),
        ToolError(f"{link.REFUSED} No such message."),
    ]
    partly, gone = tools_attachments.download_attachments(
        [HEADER["id"], "<gone@x.test> /INBOX"], str(outbox)
    )
    assert [Path(f.path).name for f in partly.files] == ["01 rates.pdf"]
    assert partly.error and partly.error.startswith("00 rates.pdf: Thunderbird")
    assert gone.files == [] and gone.error
    assert "No such message" in gone.error


def test_download_attachments_stops_when_thunderbird_is_not_there(
    addon, outbox
):
    addon.answers += [
        {**HEADER, "attachments": [PART, PART]},
        ToolError("Thunderbird is not answering."),
    ]
    with pytest.raises(ToolError, match="not answering"):
        tools_attachments.download_attachments([HEADER["id"]], str(outbox))
    assert len(addon.calls) == 2
    with pytest.raises(ToolError, match="outside the folders"):
        tools_attachments.download_attachments([HEADER["id"]], "/etc")
    assert len(addon.calls) == 2


def test_list_folders_and_profile_shape_the_answers(addon):
    inbox = {"path": "/INBOX", "name": "Inbox", "roles": ["inbox"]}
    addon.answers += [
        [{**inbox, "total": 9, "unread": 2}],
        {"address": "me@x.test", "folders": 1},
    ]
    folder = tools_folders.list_folders()[0]
    assert (folder.role, folder.total, folder.unread) == ("inbox", 9, 2)
    assert tools_account.get_profile().email_address == "me@x.test"


def test_move_and_trash_pass_the_ids_on_and_return_the_new_ones(addon):
    moved = {"folder": "/Bills", "ids": ["<a1@x.test> /Bills"]}
    addon.answers += [moved, {**moved, "folder": "/Trash"}]
    done = tools_messages.move_messages([HEADER["id"]], "/Bills")
    assert done.folder == "/Bills" and done.ids == moved["ids"]
    assert done.settled is True
    addon.answers[0]["settled"] = False
    binned = tools_messages.trash_messages([HEADER["id"]])
    assert binned.folder == "/Trash" and binned.settled is False
    assert addon.calls == [
        ("move", {"ids": [HEADER["id"]], "folder": "/Bills"}),
        ("trash", {"ids": [HEADER["id"]]}),
    ]


def test_mark_needs_a_state_and_returns_the_messages(addon):
    with pytest.raises(ToolError, match="read, flagged or both"):
        tools_messages.mark_messages([HEADER["id"]])
    assert addon.calls == []
    addon.answers.append([{**HEADER, "read": False}])
    marked = tools_messages.mark_messages([HEADER["id"]], read=False)
    assert marked[0].read is False
    assert addon.calls[0][1] == {
        "ids": [HEADER["id"]],
        "read": False,
        "flagged": None,
    }


@pytest.mark.parametrize("tool", registry.tools("thunderbird"))
def test_only_the_commands_of_reading_tools_may_run_again(addon, tool):
    given = {
        "message_id": HEADER["id"],
        "message_ids": [HEADER["id"]],
        "where": Filter(folder="/INBOX"),
        "folder": "/Bills",
        "name": "Bills",
        "expected": 1,
        "read": True,
    }
    takes = inspect.signature(tool).parameters
    addon.answers.append(ToolError("stop"))
    with pytest.raises(ToolError, match="stop"):
        tool(**{name: given[name] for name in takes if name in given})
    command, _ = addon.calls[0]
    assert (command in link.READS) is (registry.KINDS[tool] == "read")


@pytest.mark.parametrize("name", ["", "  ", "a/b"])
def test_folder_names_that_read_as_paths_are_refused(addon, name):
    with pytest.raises(ToolError, match="must not be empty"):
        tools_folders.create_folder(name)
    with pytest.raises(ToolError, match="must not be empty"):
        tools_folders.rename_folder("/Bills", name)
    assert addon.calls == []


def test_create_and_rename_folder_return_the_folder(addon):
    made = {"path": "/Bills/2026", "name": "2026", "total": 0, "unread": 0}
    addon.answers += [made, {**made, "path": "/Bills/Old", "name": "Old"}]
    assert (
        tools_folders.create_folder(" 2026 ", parent="/Bills").path
        == "/Bills/2026"
    )
    assert tools_folders.rename_folder("/Bills/2026", "Old").name == "Old"
    assert addon.calls[0] == (
        "create_folder",
        {"name": "2026", "parent": "/Bills"},
    )


@pytest.mark.anyio
async def test_more_than_fifty_messages_in_one_call_are_refused():
    config.use("thunderbird:test")
    with pytest.raises(ToolError, match="message_ids"):
        await server.build().call_tool(
            "trash_messages", {"message_ids": ["x"] * 51}
        )


def test_bulk_tools_pass_the_filter_and_the_expected_count(addon):
    addon.answers += [{"count": 240, "folder": "/Trash"}, {"count": 240}]
    where = Filter(folder="/INBOX", sender="ebay", before="2024-01-01")
    assert tools_messages.move_matching(where, "/Trash", 240).count == 240
    assert tools_messages.mark_matching(where, 240, read=True).folder == ""
    with pytest.raises(ToolError, match="one per call"):
        tools_messages.mark_matching(where, 240, read=True, flagged=True)
    command, args = addon.calls[0]
    assert command == "move_matching" and args["to"] == "/Trash"
    assert (args["folder"], args["author"]) == ("/INBOX", "ebay")
    assert args["expected"] == 240 and isinstance(args["before"], int)
    assert addon.waits == [link.LONG, link.LONG]
    marking = addon.calls[1][1]
    assert marking["set_read"] is True and marking["flagged"] is None


def test_bulk_tools_refuse_a_filter_that_matches_everything(addon):
    with pytest.raises(ToolError, match="at least one field"):
        tools_messages.move_matching(Filter(), "/Trash", 5)
    with pytest.raises(ToolError, match="at least one field"):
        tools_messages.mark_matching(Filter(), 5, read=True)
    with pytest.raises(ToolError, match="one per call"):
        tools_messages.mark_matching(Filter(folder="/INBOX"), 5)
    assert addon.calls == []


@pytest.mark.anyio
async def test_a_bulk_move_past_the_search_limit_is_refused():
    config.use("thunderbird:test")
    asked = {"where": {"folder": "/INBOX"}, "folder": "/Trash"}
    with pytest.raises(ToolError, match="expected"):
        await server.build().call_tool(
            "move_matching", {**asked, "expected": 20001}
        )


@pytest.mark.anyio
@pytest.mark.parametrize(
    "tool, change",
    [
        ("move_matching", {"folder": "/Bills"}),
        ("mark_matching", {"read": True}),
    ],
)
async def test_bulk_tools_refuse_a_field_they_do_not_know(addon, tool, change):
    config.use("thunderbird:test")
    where = {"folder": "/INBOX", "from": "rates@x.test"}
    with pytest.raises(ToolError, match="where.from"):
        await server.build().call_tool(
            tool, {"where": where, "expected": 3, **change}
        )
    assert addon.calls == []


def test_get_messages_keeps_order_drops_repeats_and_marks_failures(addon):
    second = {**HEADER, "id": "<b2@x.test> /INBOX", "plain": "two"}
    gone = ToolError(f"{link.REFUSED} No such message.")
    addon.answers += [{**HEADER, "plain": "one"}, gone, second]
    ids = [HEADER["id"], "<gone@x.test> /INBOX", HEADER["id"], second["id"]]
    first, missing, last = tools_messages.get_messages(ids, format="text")
    assert (first.body, last.body) == ("one", "two")
    assert missing.id == ids[1] and "No such message" in missing.error
    assert missing.body == "" and first.error is None
    assert len(addon.calls) == 3


def test_get_messages_stops_at_once_when_thunderbird_is_not_there(addon):
    addon.answers.append(ToolError("Thunderbird is not answering."))
    with pytest.raises(ToolError, match="not answering"):
        tools_messages.get_messages([HEADER["id"], "<b2@x.test> /INBOX"])
    assert len(addon.calls) == 1
