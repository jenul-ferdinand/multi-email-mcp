"""Label tools and single-message tools against a faked Gmail client."""

import base64

import pytest
from mcp.server.mcpserver.exceptions import ToolError

from multi_email_mcp.gmail import tools_labels, tools_messages, tools_threads


def test_create_label_asks_gmail_for_a_visible_label(gmail):
    gmail.queue.append({"id": "L1", "name": "Bills", "type": "user"})
    label = tools_labels.create_label("Bills", color="green")
    assert (label.id, label.name) == ("L1", "Bills")
    body = gmail.users().labels().create.call_args.kwargs["body"]
    assert body["name"] == "Bills"
    assert body["labelListVisibility"] == "labelShow"
    assert body["messageListVisibility"] == "show"
    assert body["color"] == {
        "backgroundColor": "#16a765",
        "textColor": "#ffffff",
    }


def test_create_label_makes_the_missing_parents_first(gmail):
    gmail.queue += [
        {"labels": [{"id": "L0", "name": "bills"}]},
        {"id": "L1", "name": "Bills/2026"},
        {"id": "L2", "name": "Bills/2026/Q1", "type": "user"},
    ]
    label = tools_labels.create_label("Bills/2026/Q1", in_label_list="hide")
    assert label.id == "L2"
    created = [
        call.kwargs["body"]
        for call in gmail.users().labels().create.call_args_list
    ]
    assert [body["name"] for body in created] == ["Bills/2026", "Bills/2026/Q1"]
    assert created[0]["labelListVisibility"] == "labelShow"
    assert created[1]["labelListVisibility"] == "labelHide"


def test_create_label_can_leave_parents_alone(gmail):
    gmail.queue.append({"id": "L2", "name": "Bills/2026"})
    tools_labels.create_label("Bills/2026", create_parents=False)
    assert gmail.users().labels().create.call_count == 1
    gmail.users().labels().list.assert_not_called()


def test_update_label_changes_only_what_was_given(gmail):
    gmail.queue.append(
        {"id": "L1", "name": "Tax", "color": {"backgroundColor": "#fb4c2f"}}
    )
    label = tools_labels.update_label("L1", color="red", in_message_list=False)
    assert label.color == "#fb4c2f"
    gmail.users().labels().patch.assert_called_once_with(
        userId="me",
        id="L1",
        body={
            "color": {"backgroundColor": "#fb4c2f", "textColor": "#ffffff"},
            "messageListVisibility": "hide",
        },
    )


def test_update_label_needs_something_to_change(gmail):
    with pytest.raises(ToolError, match="name, color or visibility"):
        tools_labels.update_label("L1")
    gmail.users().labels().patch.assert_not_called()


def test_update_label_renames_by_id(gmail):
    gmail.queue.append({"id": "L1", "name": "Tax", "type": "user"})
    assert tools_labels.update_label("L1", "Tax").name == "Tax"
    gmail.users().labels().patch.assert_called_once_with(
        userId="me", id="L1", body={"name": "Tax"}
    )


def test_delete_label_reports_the_id(gmail):
    gmail.queue.append("")
    assert tools_labels.delete_label("L1").id == "L1"
    gmail.users().labels().delete.assert_called_once_with(userId="me", id="L1")


def test_get_message_reads_one_message(gmail):
    gmail.queue.append(
        {
            "id": "m1",
            "threadId": "1a",
            "internalDate": "1700000000000",
            "payload": {
                "headers": [{"name": "Subject", "value": "Rates"}],
                "mimeType": "text/html",
                "body": {"data": "PHA-aGk8L3A-"},
            },
        }
    )
    message = tools_messages.get_message("m1")
    assert (message.thread_id, message.subject) == ("1a", "Rates")
    assert message.body == "hi" and message.html_body == ""
    assert message.view_url.endswith("authuser=me@x.test#all/thread-f:26")


def test_modify_message_labels_changes_one_message(gmail):
    gmail.queue.append(
        {"id": "m1", "threadId": "1a", "labelIds": ["STARRED", "INBOX"]}
    )
    result = tools_messages.modify_message_labels("m1", ["STARRED"], ["UNREAD"])
    assert result.label_ids == ["INBOX", "STARRED"]
    gmail.users().messages().modify.assert_called_once_with(
        userId="me",
        id="m1",
        body={"addLabelIds": ["STARRED"], "removeLabelIds": ["UNREAD"]},
    )


def test_message_spam_tools_add_and_remove_the_spam_label(gmail):
    gmail.queue += [
        {"id": "m1", "threadId": "1a", "labelIds": ["SPAM"]},
        {"id": "m1", "threadId": "1a", "labelIds": []},
    ]
    assert tools_messages.mark_message_spam("m1").label_ids == ["SPAM"]
    modify = gmail.users().messages().modify
    assert modify.call_args.kwargs["body"] == {
        "addLabelIds": ["SPAM"],
        "removeLabelIds": ["INBOX"],
    }
    assert tools_messages.unmark_message_spam("m1").label_ids == []
    assert modify.call_args.kwargs["body"] == {
        "addLabelIds": [],
        "removeLabelIds": ["SPAM"],
    }


def test_trash_and_untrash_one_message(gmail):
    gmail.queue += [{"id": "m1"}, {"id": "m1"}]
    assert tools_messages.trash_message("m1").trashed is True
    assert tools_messages.untrash_message("m1").trashed is False
    gmail.users().messages().trash.assert_called_once_with(userId="me", id="m1")
    gmail.users().messages().untrash.assert_called_once_with(
        userId="me", id="m1"
    )


def test_thread_spam_tools_cover_every_message(gmail):
    gmail.queue += [
        {
            "id": "1a",
            "messages": [{"labelIds": ["SPAM"]}, {"labelIds": ["SPAM"]}],
        },
        {"id": "1a", "messages": [{"labelIds": []}]},
    ]
    assert tools_threads.mark_thread_spam("1a").label_ids == ["SPAM"]
    modify = gmail.users().threads().modify
    assert modify.call_args.kwargs["body"] == {
        "addLabelIds": ["SPAM"],
        "removeLabelIds": ["INBOX"],
    }
    assert tools_threads.unmark_thread_spam("1a").label_ids == []
    assert modify.call_args.kwargs["body"] == {"removeLabelIds": ["SPAM"]}


HTML_MESSAGE = {
    "id": "m1",
    "threadId": "1a",
    "payload": {
        "headers": [{"name": "Subject", "value": "Rates"}],
        "mimeType": "text/html",
        "body": {"data": "PHA-aGk8L3A-"},
    },
}


def test_get_message_as_html_keeps_the_source(gmail):
    gmail.queue.append(HTML_MESSAGE)
    message = tools_messages.get_message("m1", format="html")
    assert (message.body, message.html_body) == ("hi", "<p>hi</p>")
    assert gmail.users().messages().get.call_args.kwargs["format"] == "full"


def test_get_message_as_metadata_has_no_body(gmail):
    gmail.queue.append(
        {"id": "m1", "threadId": "1a", "payload": HTML_MESSAGE["payload"]}
    )
    message = tools_messages.get_message("m1", format="metadata")
    assert (message.subject, message.body) == ("Rates", "")
    assert gmail.users().messages().get.call_args.kwargs["format"] == "metadata"


def test_get_message_as_raw_returns_the_source(gmail):
    source = b"From: ann@x.test\r\nSubject: Rates\r\n\r\nDue soon.\r\n"
    raw = base64.urlsafe_b64encode(source).decode()
    gmail.queue.append({"id": "m1", "threadId": "1a", "raw": raw})
    message = tools_messages.get_message(
        "m1", max_chars_per_message=20, format="raw"
    )
    assert (message.sender, message.subject) == ("ann@x.test", "Rates")
    assert message.raw == source.decode()[:20] and message.truncated
    assert gmail.users().messages().get.call_args.kwargs["format"] == "raw"


def test_formats_that_skip_files_do_not_say_there_are_none(gmail):
    source = base64.urlsafe_b64encode(b"Subject: Rates\r\n\r\nhi").decode()
    gmail.queue += [
        {"id": "m1", "payload": {"mimeType": "multipart/mixed"}},
        {"id": "m1", "raw": source},
        HTML_MESSAGE,
    ]
    assert (
        tools_messages.get_message("m1", format="metadata").attachments is None
    )
    assert tools_messages.get_message("m1", format="raw").attachments is None
    assert tools_messages.get_message("m1").attachments == []


def test_get_thread_passes_the_format_and_links_to_gmail(gmail):
    gmail.queue.append({"id": "1a", "messages": [HTML_MESSAGE]})
    thread = tools_threads.get_thread("1a", format="metadata")
    assert thread.view_url.endswith("authuser=me@x.test#all/thread-f:26")
    assert thread.messages[0].body == ""
    assert thread.messages[0].attachments is None
    assert gmail.users().threads().get.call_args.kwargs["format"] == "metadata"
