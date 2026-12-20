"""Sending tools against a faked Gmail client. Nothing leaves the machine."""

import base64
from email.message import EmailMessage

import pytest
from mcp.server.mcpserver.exceptions import ToolError

from multi_email_mcp import tools_send

SENT = {"id": "s1", "threadId": "t1"}


def original(**headers):
    names = {"Message_ID": "Message-ID", "Reply_To": "Reply-To"}
    return {
        "id": "m1",
        "threadId": "t1",
        "payload": {
            "headers": [
                {"name": names.get(name, name), "value": value}
                for name, value in headers.items()
            ]
        },
    }


def test_send_message_sends_a_new_plain_text_mail(gmail, sent):
    gmail.queue.append(SENT)
    result = tools_send.send_message("a@x.test", "Hi", "hello", cc="b@x.test")
    assert (result.message_id, result.thread_id) == ("s1", "t1")
    msg = sent(gmail.users().messages().send.call_args)
    assert (msg["To"], msg["Cc"], msg["Subject"]) == (
        "a@x.test",
        "b@x.test",
        "Hi",
    )
    assert msg.get_content().strip() == "hello"


def test_send_message_refuses_to_send_to_nobody(gmail):
    with pytest.raises(ToolError, match="at least one recipient"):
        tools_send.send_message(subject="Hi", body="hello")
    gmail.users().messages().send.assert_not_called()


def test_send_message_sends_an_existing_draft_untouched(gmail):
    gmail.queue.append(SENT)
    assert tools_send.send_message(draft_id="d1").message_id == "s1"
    gmail.users().drafts().send.assert_called_once_with(
        userId="me", body={"id": "d1"}
    )
    gmail.users().messages().send.assert_not_called()


def test_reply_goes_to_the_sender_inside_the_thread(gmail, sent):
    gmail.queue += [
        original(
            From="Ann <ann@x.test>",
            To="me@x.test, bob@x.test",
            Subject="Rates",
            Message_ID="<1@x>",
        ),
        SENT,
    ]
    tools_send.reply("m1", "thanks")
    send = gmail.users().messages().send.call_args
    assert send.kwargs["body"]["threadId"] == "t1"
    msg = sent(send)
    assert (msg["To"], msg["Cc"]) == ("Ann <ann@x.test>", None)
    assert (msg["Subject"], msg["In-Reply-To"]) == ("Re: Rates", "<1@x>")


def test_reply_all_copies_everyone_but_this_account(gmail, sent):
    gmail.queue += [
        original(
            From="ann@x.test",
            Reply_To="list@x.test",
            To="Me <ME@x.test>, bob@x.test",
            Cc="cat@x.test, list@x.test",
            Subject="Re: Rates",
        ),
        {"emailAddress": "me@x.test"},
        SENT,
    ]
    tools_send.reply("m1", "thanks", reply_all=True)
    msg = sent(gmail.users().messages().send.call_args)
    assert msg["To"] == "list@x.test"
    assert msg["Cc"] == "bob@x.test, cat@x.test"
    assert msg["Subject"] == "Re: Rates"


def test_forward_carries_the_text_and_the_attachments(gmail, sent):
    mail = EmailMessage()
    mail["From"] = "ann@x.test"
    mail["To"] = "me@x.test"
    mail["Subject"] = "Rates notice"
    mail.set_content("Your rates are due.")
    mail.add_attachment(
        b"%PDF-1.7", maintype="application", subtype="pdf", filename="rates.pdf"
    )
    raw = base64.urlsafe_b64encode(mail.as_bytes()).decode()
    gmail.queue += [{"raw": raw}, SENT]
    tools_send.forward("m1", "bob@x.test", "See below.")
    send = gmail.users().messages().send.call_args
    assert "threadId" not in send.kwargs["body"]
    msg = sent(send)
    assert (msg["To"], msg["Subject"]) == ("bob@x.test", "Fwd: Rates notice")
    text = msg.get_body().get_content()
    assert text.startswith("See below.")
    assert "From: ann@x.test" in text and "Your rates are due." in text
    (attachment,) = msg.iter_attachments()
    assert attachment.get_filename() == "rates.pdf"
    assert attachment.get_payload(decode=True) == b"%PDF-1.7"
