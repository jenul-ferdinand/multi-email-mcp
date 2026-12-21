"""Sending tools against a faked Gmail client. Nothing leaves the machine."""

import base64
from email.message import EmailMessage

import pytest
from mcp.server.mcpserver.exceptions import ToolError

from multi_email_mcp.gmail import tools_send

SENT = {"id": "s1", "threadId": "1a"}


def original(**headers):
    names = {"Message_ID": "Message-ID", "Reply_To": "Reply-To"}
    return {
        "id": "m1",
        "threadId": "1a",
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
    assert (result.message_id, result.thread_id) == ("s1", "1a")
    assert (result.to, result.cc) == ("a@x.test", "b@x.test")
    assert result.view_url.endswith("authuser=me@x.test#all/thread-f:26")
    assert gmail.retries == [0]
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
    assert send.kwargs["body"]["threadId"] == "1a"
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
    mail["Message-ID"] = "<1@x>"
    mail.set_content("Your rates are due.")
    mail.add_attachment(
        b"%PDF-1.7", maintype="application", subtype="pdf", filename="rates.pdf"
    )
    raw = base64.urlsafe_b64encode(mail.as_bytes()).decode()
    gmail.queue += [{"raw": raw, "threadId": "1a"}, SENT]
    tools_send.forward("m1", "bob@x.test", "See below.")
    send = gmail.users().messages().send.call_args
    assert send.kwargs["body"]["threadId"] == "1a"
    msg = sent(send)
    assert (msg["To"], msg["Subject"]) == ("bob@x.test", "Fwd: Rates notice")
    assert msg["In-Reply-To"] == "<1@x>"
    text = msg.get_body(("plain",)).get_content()
    assert text.startswith("See below.")
    assert "From: ann@x.test" in text and "Your rates are due." in text
    (attachment,) = msg.iter_attachments()
    assert attachment.get_filename() == "rates.pdf"
    assert attachment.get_payload(decode=True) == b"%PDF-1.7"


def test_reply_needs_some_text(gmail):
    with pytest.raises(ToolError, match="body or an html_body"):
        tools_send.reply("m1")
    gmail.users().messages().send.assert_not_called()


def test_send_message_attaches_a_file_from_an_allowed_folder(
    gmail, sent, outbox
):
    gmail.queue.append(SENT)
    tools_send.send_message(
        "a@x.test", "Rates", "attached", attachments=[str(outbox / "rates.pdf")]
    )
    msg = sent(gmail.users().messages().send.call_args)
    (attachment,) = msg.iter_attachments()
    assert attachment.get_filename() == "rates.pdf"
    assert attachment.get_content_type() == "application/pdf"
    assert attachment.get_payload(decode=True) == b"%PDF-1.7"


def test_send_message_refuses_a_file_outside_the_allowed_folders(
    gmail, outbox, tmp_path
):
    secret = tmp_path / "id_rsa"
    secret.write_text("private key")
    (outbox / "link.pdf").symlink_to(secret)
    for path in (secret, outbox / "link.pdf", outbox / ".." / "id_rsa"):
        with pytest.raises(ToolError, match="outside the folders"):
            tools_send.send_message(
                "a@x.test", "Hi", "x", attachments=[str(path)]
            )
    gmail.users().messages().send.assert_not_called()


def test_send_message_with_html_and_an_inline_image(gmail, sent, outbox):
    (outbox / "logo.png").write_bytes(b"\x89PNG")
    gmail.queue.append(SENT)
    tools_send.send_message(
        "a@x.test",
        "Hi",
        html_body='<p>Hello</p><img src="cid:image0">',
        inline_images=[str(outbox / "logo.png")],
    )
    msg = sent(gmail.users().messages().send.call_args)
    assert msg.get_body(("plain",)).get_content().strip() == "Hello"
    assert "<p>Hello</p>" in msg.get_body(("html",)).get_content()
    images = [p for p in msg.walk() if p.get_content_type() == "image/png"]
    assert [p["Content-ID"] for p in images] == ["<image0>"]


def test_inline_images_need_an_html_body(gmail, outbox):
    with pytest.raises(ToolError, match="need an html_body"):
        tools_send.send_message(
            "a@x.test", "Hi", "x", inline_images=[str(outbox / "rates.pdf")]
        )


def test_signature_goes_under_plain_and_html_bodies(gmail, sent, monkeypatch):
    monkeypatch.setattr(tools_send.auth, "signature", lambda: "<b>Ann</b>")
    gmail.queue.append(SENT)
    tools_send.send_message(
        "a@x.test", "Hi", "first line\n<second>", include_signature=True
    )
    msg = sent(gmail.users().messages().send.call_args)
    plain = msg.get_body(("plain",)).get_content()
    rich = msg.get_body(("html",)).get_content()
    assert plain.strip().endswith("Ann") and "<b>" not in plain
    assert "first line<br>&lt;second&gt;" in rich and "<b>Ann</b>" in rich


def test_reply_to_a_message_this_account_sent_goes_to_its_recipients(
    gmail, sent
):
    gmail.queue += [
        original(
            From="Me <me@x.test>",
            To="ann@x.test",
            Cc="bob@x.test",
            Subject="Rates",
        ),
        SENT,
    ]
    result = tools_send.reply("m1", "one more thing", reply_all=True)
    msg = sent(gmail.users().messages().send.call_args)
    assert (msg["To"], msg["Cc"]) == ("ann@x.test", "bob@x.test")
    assert (result.to, result.cc) == ("ann@x.test", "bob@x.test")


def test_a_send_still_succeeds_when_the_gmail_link_cannot_be_built(
    gmail, monkeypatch
):
    def fail():
        raise ToolError("Gmail API error 429")

    monkeypatch.setattr(tools_send.auth, "address", fail)
    gmail.queue.append(SENT)
    result = tools_send.send_message("a@x.test", "Hi", "hello")
    assert (result.message_id, result.view_url) == ("s1", "")
