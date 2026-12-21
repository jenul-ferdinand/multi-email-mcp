"""Draft tools against a faked Gmail client."""

import base64

from mcp.server.mcpserver.exceptions import ToolError

from multi_email_mcp.gmail import tools_drafts


def b64(text):
    return base64.urlsafe_b64encode(text.encode()).decode()


def draft(draft_id, **headers):
    return {
        "id": draft_id,
        "message": {
            "id": "m-" + draft_id,
            "threadId": "9a",
            "internalDate": "1700000000000",
            "snippet": "old body",
            "payload": {
                "headers": [
                    {"name": name.replace("_", "-"), "value": value}
                    for name, value in headers.items()
                ],
                "mimeType": "text/plain",
                "body": {"data": b64("old body")},
            },
        },
    }


SAVED = {"id": "d1", "message": {"id": "m2", "threadId": "9a"}}


def test_create_draft_as_a_reply_threads_under_the_last_message(gmail, sent):
    last = {"payload": {"headers": [{"name": "Message-ID", "value": "<1@x>"}]}}
    gmail.queue += [{"messages": [{}, last]}, SAVED]
    ref = tools_drafts.create_draft("a@x.test", "Re: Hi", "hello", "", "", "9a")
    assert (ref.draft_id, ref.thread_id) == ("d1", "9a")
    assert ref.view_url.endswith("authuser=me@x.test#all/thread-f:154")
    create = gmail.users().drafts().create.call_args
    assert create.kwargs["body"]["message"]["threadId"] == "9a"
    assert sent(create)["In-Reply-To"] == "<1@x>"


def test_get_draft_reads_the_message_inside(gmail):
    gmail.queue.append(draft("d1", To="a@x.test", Subject="Hi"))
    got = tools_drafts.get_draft("d1")
    assert got.draft_id == "d1"
    assert (got.message.to, got.message.body) == ("a@x.test", "old body")


def test_list_drafts_summarises_and_marks_failures(gmail):
    gmail.queue.append(
        {"drafts": [{"id": "d1"}, {"id": "d2"}], "nextPageToken": "next"}
    )
    gmail.batch["d1"] = draft("d1", To="a@x.test", Subject="Hi")
    gmail.queue.append(ToolError("Gmail API error 404"))
    listing = tools_drafts.list_drafts("to:a@x.test")
    ok, failed = listing.drafts
    assert (ok.to, ok.subject, ok.thread_id) == ("a@x.test", "Hi", "9a")
    assert failed.error == "could not load"
    assert listing.next_page_token == "next"


def test_update_draft_keeps_what_was_not_given(gmail, sent):
    old = draft(
        "d1",
        From="alias@x.test",
        To="a@x.test",
        Subject="Old",
        In_Reply_To="<1@x>",
    )
    gmail.queue += [old, SAVED]
    ref = tools_drafts.update_draft("d1", subject="New")
    assert ref.message_id == "m2"
    update = gmail.users().drafts().update.call_args
    assert update.kwargs["id"] == "d1"
    assert update.kwargs["body"]["message"]["threadId"] == "9a"
    msg = sent(update)
    assert (msg["Subject"], msg["To"]) == ("New", "a@x.test")
    assert msg["In-Reply-To"] == "<1@x>"
    assert msg["From"] == "alias@x.test"
    assert msg.get_content().strip() == "old body"


def test_delete_draft_reports_the_id(gmail):
    gmail.queue.append("")
    assert tools_drafts.delete_draft("d1").id == "d1"
    gmail.users().drafts().delete.assert_called_once_with(userId="me", id="d1")


def test_update_draft_replaces_text_and_takes_new_files(gmail, sent, outbox):
    old = draft("d1", To="a@x.test", Subject="Old")
    gmail.queue += [old, SAVED]
    tools_drafts.update_draft(
        "d1",
        html_body="<p>New <b>text</b></p>",
        attachments=[str(outbox / "rates.pdf")],
    )
    msg = sent(gmail.users().drafts().update.call_args)
    assert msg.get_body(("plain",)).get_content().strip() == "New text"
    assert "<b>text</b>" in msg.get_body(("html",)).get_content()
    assert [a.get_filename() for a in msg.iter_attachments()] == ["rates.pdf"]


def test_get_draft_passes_the_format_to_gmail(gmail):
    gmail.queue.append(draft("d1", To="a@x.test", Subject="Hi"))
    got = tools_drafts.get_draft("d1", format="metadata")
    assert gmail.users().drafts().get.call_args.kwargs["format"] == "metadata"
    assert (got.message.subject, got.message.body) == ("Hi", "")
