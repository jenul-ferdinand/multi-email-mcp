"""Label tools and single-message tools against a faked Gmail client."""

from multi_email_mcp import tools_labels, tools_messages, tools_threads


def test_create_label_asks_gmail_for_a_visible_label(gmail):
    gmail.queue.append({"id": "L1", "name": "Bills/2026", "type": "user"})
    label = tools_labels.create_label("Bills/2026")
    assert (label.id, label.name) == ("L1", "Bills/2026")
    body = gmail.users().labels().create.call_args.kwargs["body"]
    assert body["name"] == "Bills/2026"
    assert body["labelListVisibility"] == "labelShow"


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
            "threadId": "t1",
            "internalDate": "1700000000000",
            "payload": {
                "headers": [{"name": "Subject", "value": "Rates"}],
                "mimeType": "text/html",
                "body": {"data": "PHA-aGk8L3A-"},
            },
        }
    )
    message = tools_messages.get_message("m1")
    assert (message.thread_id, message.subject) == ("t1", "Rates")
    assert message.body == "hi"


def test_modify_message_labels_changes_one_message(gmail):
    gmail.queue.append(
        {"id": "m1", "threadId": "t1", "labelIds": ["STARRED", "INBOX"]}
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
        {"id": "m1", "threadId": "t1", "labelIds": ["SPAM"]},
        {"id": "m1", "threadId": "t1", "labelIds": []},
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
            "id": "t1",
            "messages": [{"labelIds": ["SPAM"]}, {"labelIds": ["SPAM"]}],
        },
        {"id": "t1", "messages": [{"labelIds": []}]},
    ]
    assert tools_threads.mark_thread_spam("t1").label_ids == ["SPAM"]
    modify = gmail.users().threads().modify
    assert modify.call_args.kwargs["body"] == {
        "addLabelIds": ["SPAM"],
        "removeLabelIds": ["INBOX"],
    }
    assert tools_threads.unmark_thread_spam("t1").label_ids == []
    assert modify.call_args.kwargs["body"] == {"removeLabelIds": ["SPAM"]}
